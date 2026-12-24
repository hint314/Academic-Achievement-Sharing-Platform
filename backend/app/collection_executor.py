"""用 MySQL 领取后台任务。网络请求不占事务，每条成果与检查点一起提交。"""
import argparse
import logging
import os
import time
import uuid
from contextlib import contextmanager
from datetime import timedelta, timezone
from email.utils import parsedate_to_datetime

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import DataError, OperationalError

from . import collect, collection_service as service
from .db import engine, tables

LEASE = timedelta(seconds=90)
RETRY_MINUTES = (1, 2, 4, 8)
logger = logging.getLogger(__name__)


@contextmanager
def schedule_lock(db, window):
    """只串行化调度认领。窗口记录提交后释放锁，网络请求不占锁。"""
    if window is None:
        yield True
        return
    with db.begin():
        name = 'aasp.schedule.' + uuid.uuid5(uuid.NAMESPACE_URL, db.engine.url.database).hex
        acquired = db.exec_driver_sql('SELECT GET_LOCK(%s, 0)', (name,)).scalar_one()
    if acquired != 1:
        yield False
        return
    try:
        yield True
    finally:
        with db.begin():
            db.exec_driver_sql('SELECT RELEASE_LOCK(%s)', (name,))


def claim(*, window=None):
    task = tables()['ingestion_task']
    with engine().connect() as db, schedule_lock(db, window) as acquired:
        if not acquired:
            return None
        with db.begin():
            if window is not None:
                # 只查在线任务。已完成或暂停的任务仍保留该分钟的认领记录。
                used = select(task.c.id).select_from(task.join(tables()['collection_job'])).where(
                    task.c.checkpoint['schedule_window'].as_string() >= window).limit(1)
                if db.scalar(used) is not None:
                    return None
            heads = service.queue_heads(db, collect.now())
        # 每个候选单独开启事务，先锁定再读取，避免复用扫描队列时的旧快照。
        for task_id in heads:
            with db.begin():
                now = collect.now()
                row = service.lock_candidate(db, task_id, now)
                if not row:
                    continue
                owner = uuid.uuid4().hex
                values = dict(
                    status='RUNNING', lease_owner=owner, lease_expires_at=now + LEASE,
                    heartbeat_at=now, version=row.version + 1, started_at=row.started_at or now,
                    next_retry_at=None, error_code=None)
                if window is not None:
                    if now.isoformat(timespec='minutes') != window:
                        return None
                    values['checkpoint'] = dict(row.checkpoint, schedule_window=window)
                db.execute(update(task).where(task.c.id == row.id).values(**values))
                return row.id, owner
    return None


def owned(db, task_id, owner):
    row = service.find(db, task_id, lock=True)
    if row.status != 'RUNNING' or row.lease_owner != owner or row.lease_expires_at <= collect.now():
        return None
    if service.allowed_source(db, row.source_id) != row.source_key:
        finish(db, row, 'FAILED', 'SOURCE_DISABLED')
        return None
    return row


def finish(db, row, status, error=None, **values):
    task = tables()['ingestion_task']
    now = collect.now()
    db.execute(update(task).where(task.c.id == row.id).values(
        status=status, error_code=error, heartbeat_at=now, lease_owner=None, lease_expires_at=None,
        finished_at=None if status == 'RETRYING' else now, version=row.version + 1, **values))


def failure(exc):
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return 'TIMEOUT', True
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return ('RATE_LIMITED', False) if code == 429 else ('SOURCE_HTTP_ERROR', code >= 500)
    if isinstance(exc, RuntimeError):
        message = str(exc).lower()
        # 兼容只报告限流文本的旧来源。
        if 'rate limit' in message:
            return 'RATE_LIMITED', False
        if 'interactive verification' in message:
            return 'SOURCE_VERIFICATION_REQUIRED', False
        if 'non-json' in message:
            return 'SOURCE_RESPONSE_INVALID', False
    if isinstance(exc, httpx.TransportError):
        return 'NETWORK_ERROR', True
    if isinstance(exc, OperationalError):
        return 'DATABASE_ERROR', True
    return 'IMPORT_FAILED', False


def rate_limit_deadline(exc, now):
    """优先尊重来源的秒数或 HTTP 日期，取不到时沿用首档退避。"""
    if isinstance(exc, httpx.HTTPStatusError):
        value = exc.response.headers.get('Retry-After', '').strip()
        try:
            if value.isascii() and value.isdecimal():
                return now + timedelta(seconds=int(value))
            date = parsedate_to_datetime(value)
            if date.tzinfo is not None:
                return date.astimezone(timezone.utc).replace(tzinfo=None)
        except (ValueError, OverflowError):
            pass
    return now + timedelta(minutes=RETRY_MINUTES[0])


def record_failure(task_id, owner, exc):
    code, transient = failure(exc)
    logger.warning('任务 %s 执行异常 %s (%s)', task_id, code, type(exc).__name__)
    with engine().begin() as db:
        row = owned(db, task_id, owner)
        if not row:
            return
        if code == 'RATE_LIMITED':
            # 当前任务不自动重试，后续任务也不能绕过来源的等待期。
            until = rate_limit_deadline(exc, collect.now()).isoformat(timespec='microseconds')
            cp = dict(row.checkpoint)
            cp['request_after'] = max(cp.get('request_after', ''), until)
            finish(db, row, 'FAILED', code, checkpoint=cp)
        elif transient and row.retry_count < len(RETRY_MINUTES):
            delay = timedelta(minutes=RETRY_MINUTES[row.retry_count])
            finish(db, row, 'RETRYING', code, next_retry_at=collect.now() + delay,
                   retry_count=row.retry_count + 1)
        else:
            finish(db, row, 'FAILED', code)


def fetch_page(source, params, offset):
    """现有适配器一次返回至多 25 条，固定分页样本可替换此入口。"""
    if offset:
        raise ValueError('当前来源只支持单批采样')
    fetch = {'openalex': collect.fetch_openalex, 'dblp': collect.fetch_dblp}[source]
    return fetch(params['query'], params['limit']), True


def save_page(task_id, owner, records, last):
    job, task = tables()['collection_job'], tables()['ingestion_task']
    with engine().begin() as db:
        row = owned(db, task_id, owner)
        if not row:
            return False
        cp = dict(row.checkpoint)
        end = cp['offset'] + len(records)
        if end > row.parameters['limit'] or (not records and not last):
            raise ValueError('来源分页超出采样范围或没有进展')
        if last or end == row.parameters['limit']:
            cp['total'] = end
        if not records:
            finish(db, row, 'SUCCEEDED', checkpoint=cp,
                   error='RECORD_INVALID' if row.progress['failed'] else None)
            return False
        # 固化当前页，恢复时即使远端排序改变也从同一条记录继续。
        db.execute(update(job).where(job.c.task_id == task_id).values(page_data=records))
        now = collect.now()
        db.execute(update(task).where(task.c.id == task_id).values(
            checkpoint=cp, lease_expires_at=now + LEASE, heartbeat_at=now, version=row.version + 1))
        return True


def import_one(db, row, records):
    t = tables()
    job, task = t['collection_job'], t['ingestion_task']
    cp, progress = dict(row.checkpoint), dict(row.progress)
    work = records[cp['index']]
    try:
        with db.begin_nested():
            result = collect.import_record(db, t, work, row.id, row.run_id, row.source_id,
                                           row.requested_by, row.source_key)
    except (ValueError, DataError):
        # 单行校验或字段长度错误只回滚此行，保留位置便于对账。
        result = 'failed'
        cp.setdefault('invalid_rows', []).append(cp['offset'] + cp['index'] + 1)
    progress[result] += 1
    cp['index'] += 1
    if cp['index'] == len(records):
        cp.update(offset=cp['offset'] + len(records), index=0)
        db.execute(update(job).where(job.c.task_id == row.id).values(page_data=None))
        if cp['offset'] == cp.get('total'):
            finish(db, row, 'SUCCEEDED', 'RECORD_INVALID' if progress['failed'] else None,
                   checkpoint=cp, progress=progress)
            return False
    now = collect.now()
    db.execute(update(task).where(task.c.id == row.id).values(
        checkpoint=cp, progress=progress, version=row.version + 1,
        heartbeat_at=now, lease_expires_at=now + LEASE))
    return True


def step(task_id, owner):
    """获取一页或提交一行。每步重新检查所有权、暂停、停止和许可。"""
    job = tables()['collection_job']
    with engine().begin() as db:
        row = owned(db, task_id, owner)
        if not row:
            return False
        records = db.scalar(select(job.c.page_data).where(job.c.task_id == task_id))
        if records:
            return import_one(db, row, records)
        if not service.reserve_request(db, row, collect.now()):
            return False
    # 预约提交后管理员可能已暂停、停止或重新分配任务。派发前重新读取最新租约。
    with engine().begin() as db:
        row = owned(db, task_id, owner)
        if not row:
            return False
    records, last = fetch_page(row.source_key, row.parameters, row.checkpoint['offset'])
    return save_page(task_id, owner, records, last)


def run_once(*, window=None):
    lease = claim(window=window)
    if not lease:
        return False
    if window is not None:
        logger.info('调度窗口 %sZ 任务 %s 已认领 RUNNING', window, lease[0])
    try:
        while step(*lease):
            pass
    except Exception as exc:
        record_failure(*lease, exc)
    if window is not None:
        with engine().connect() as db:
            row = service.find(db, lease[0])
            logger.info('调度窗口 %sZ 任务 %s 状态 %s offset=%s index=%s', window, row.id,
                        row.status, row.checkpoint['offset'], row.checkpoint['index'])
    return True


def schedule_once():
    """显式启用后，每个 UTC 自然分钟至多自动认领一次，不创建轮询线程。"""
    if os.environ.get('AASP_SCHEDULER_ENABLED') != '1':
        logger.info('自动调度未启用')
        return False
    return run_once(window=collect.now().isoformat(timespec='minutes'))


def main():
    parser = argparse.ArgumentParser(description='独立运行 AASP 采集任务执行器')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--init-source', choices=collect.SOURCES, help='仅登记经确认的来源，不执行采集')
    mode.add_argument('--once', action='store_true', help='至多执行一个就绪任务后退出')
    mode.add_argument('--schedule-once', action='store_true',
                      help='单次调度，需设置 AASP_SCHEDULER_ENABLED=1，每 UTC 分钟最多认领一次')
    args = parser.parse_args()
    if args.schedule_once:
        # 仅打开执行器日志，避免 HTTP 客户端打印包含查询参数的来源地址。
        logging.basicConfig(format='%(message)s')
        logger.setLevel(logging.INFO)
        print('本轮已认领任务' if schedule_once() else '本轮未认领任务')
        return
    if args.init_source:
        with engine().begin() as db:
            _, source_id = collect.ensure_context(db, tables(), args.init_source)
        print(f'已登记来源 {args.init_source}，编号 {source_id}')
        return
    if args.once:
        print('已执行一轮，请查询任务状态' if run_once() else '没有就绪任务')
        return
    while True:
        try:
            if not run_once():
                time.sleep(1)
        except OperationalError:
            # 数据库暂时离线时等待重连，遗留任务随后按租约接管。
            logger.warning('数据库暂时不可用，5 秒后重新连接')
            time.sleep(5)


if __name__ == '__main__':
    main()
