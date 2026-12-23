"""管理员任务的事务边界、授权来源和状态迁移。"""
import uuid
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import and_, func, insert, or_, select, update

from . import collect
from .db import tables

ACTIONS = {
    'pauses': ({'RUNNING', 'RETRYING'}, 'PAUSED'),
    'resumptions': ({'PAUSED'}, 'PENDING'),
    'stops': ({'PENDING', 'RUNNING', 'PAUSED', 'RETRYING'}, 'STOPPED'),
    'retries': ({'FAILED'}, 'PENDING'),
}


def source_key(source):
    if source and source.enabled and source.license_status == 'APPROVED':
        for key, config in collect.SOURCES.items():
            if source.name == config['name'] and source.entry_url == config['url']:
                return key
    return None


def allowed_source(db, source_id):
    source = tables()['data_source']
    return source_key(db.execute(select(source).where(source.c.id == source_id)
                                 .with_for_update(read=True)).first())


def jobs():
    task, job = tables()['ingestion_task'], tables()['collection_job']
    return select(task, job.c.source_key).select_from(task.join(job))


def due(now):
    task = tables()['ingestion_task']
    return or_(and_(task.c.status == 'PENDING',
                    or_(task.c.scheduled_at.is_(None), task.c.scheduled_at <= now)),
               and_(task.c.status == 'RETRYING', task.c.next_retry_at <= now),
               and_(task.c.status == 'RUNNING', task.c.lease_expires_at <= now))


def queue_heads(db, now):
    """每个来源只取最早的就绪任务，离线导入和命令行任务不参与排队。"""
    task, job = tables()['ingestion_task'], tables()['collection_job']
    head = func.min(task.c.id)
    return db.scalars(select(head).select_from(task.join(job)).where(due(now))
                      .group_by(task.c.source_id).order_by(head)).all()


def source_blocked(db, row, now, *, cached=False):
    """同一来源只保留一个有效租约。读缓存无需访问来源，不消耗请求间隔。"""
    task, job = tables()['ingestion_task'], tables()['collection_job']
    blocked = and_(task.c.id != row.id, task.c.status == 'RUNNING', task.c.lease_expires_at > now)
    if not cached:
        blocked = or_(blocked, and_(task.c.status == 'RETRYING', task.c.next_retry_at > now),
                      task.c.checkpoint['request_after'].as_string() > now.isoformat(timespec='microseconds'))
    return db.scalar(select(task.c.id).select_from(task.join(job)).where(
        task.c.source_id == row.source_id, blocked).limit(1)) is not None


def lock_candidate(db, task_id, now):
    """先锁候选，再锁来源并核对全队列。并发执行器跳过被占用的来源。"""
    task, job, source = (tables()[key] for key in ('ingestion_task', 'collection_job', 'data_source'))
    row = db.execute(jobs().add_columns(job.c.page_data).where(task.c.id == task_id, due(now))
                     .with_for_update(skip_locked=True)).first()
    if not row:
        return None
    locked = db.scalar(select(source.c.id).where(source.c.id == row.source_id)
                       .with_for_update(skip_locked=True))
    if not locked or source_blocked(db, row, now, cached=bool(row.page_data)):
        return None
    return row


def reserve_request(db, row, now):
    """发请求之前提交限频时间，进程中断、暂停和停止均不能抹掉这次访问。"""
    task, source = tables()['ingestion_task'], tables()['data_source']
    by_id = update(task).where(task.c.id == row.id)
    if source_blocked(db, row, now):
        # 翻页等待时保留 RUNNING 和检查点，释放租约，管理员仍可暂停或停止。
        db.execute(by_id.values(lease_owner=None, lease_expires_at=now))
        return False
    policy = db.scalar(select(source.c.access_policy).where(source.c.id == row.source_id))
    seconds = policy.get('request_interval_seconds') if isinstance(policy, dict) else None
    if type(seconds) not in (int, float) or seconds <= 0:
        seconds = 2  # 与 collect.ensure_context 登记来源时的默认值一致。
    deadline = now + timedelta(seconds=seconds)
    db.execute(by_id.values(checkpoint=dict(
        row.checkpoint, request_after=deadline.isoformat(timespec='microseconds'))))
    return True


def find(db, task_id, lock=False):
    stmt = jobs().where(tables()['ingestion_task'].c.id == task_id)
    row = db.execute(stmt.with_for_update() if lock else stmt).first()
    if not row:
        raise HTTPException(404, '采集任务不存在')
    return row


def view(task):
    return dict(task_id=str(task.id), source_id=str(task.source_id), run_id=task.run_id,
                status=task.status, version=str(task.version), progress=task.progress,
                processed=sum(task.progress.values()), total=task.checkpoint.get('total'),
                error_code=task.error_code)


def audit(db, task, actor, action):
    db.execute(insert(tables()['audit_log']).values(
        entity_type='ingestion_task', entity_id=task.id, actor_id=actor, action=action,
        trace_id=task.run_id, details={'status': task.status, 'version': task.version}))


def create(db, actor, payload):
    t = tables()
    task, job = t['ingestion_task'], t['collection_job']
    params = payload.parameters.model_dump()
    source_id = int(payload.source_id)
    # 同一管理员的并发创建串行核对，重发不消耗新的任务号。
    db.execute(select(t['account'].c.id).where(t['account'].c.id == actor).with_for_update()).one()
    previous = db.execute(jobs().where(job.c.actor_id == actor,
                                       job.c.request_key == payload.request_key)).first()
    if previous:
        if previous.source_id != source_id or previous.parameters != params:
            raise HTTPException(409, '该请求键已用于其他采集参数')
        return view(previous)
    key = allowed_source(db, source_id)
    if not key:
        raise HTTPException(422, '来源未启用、未获许可或不支持采集')
    task_id = db.execute(insert(task).values(
        source_id=source_id, requested_by=actor, parameters=params, run_id=str(uuid.uuid4()),
        checkpoint={'offset': 0, 'index': 0}, progress=dict(published=0, unchanged=0,
                                                           review_required=0, failed=0),
    )).inserted_primary_key[0]
    db.execute(insert(job).values(task_id=task_id, actor_id=actor, request_key=payload.request_key,
                                  source_key=key))
    row = find(db, task_id)
    audit(db, row, actor, 'CREATE')
    return view(row)


def command(db, task_id, actor, action, payload):
    row = find(db, task_id, lock=True)
    t = tables()
    task, cmd = t['ingestion_task'], t['collection_command']
    version = int(payload.expected_version)
    previous = db.execute(select(cmd).where(
        cmd.c.task_id == task_id, cmd.c.actor_id == actor,
        cmd.c.command_key == payload.command_key)).first()
    if previous:
        if previous.action != action or previous.expected_version != version:
            raise HTTPException(409, '该操作键已用于其他指令')
        return view(row)
    allowed, target = ACTIONS[action]
    if row.version != version or row.status not in allowed:
        raise HTTPException(409, '任务版本或状态已变化，请刷新后重试')
    if target == 'PENDING' and allowed_source(db, row.source_id) != row.source_key:
        raise HTTPException(409, '来源已停用或许可已变更')
    db.execute(insert(cmd).values(task_id=task_id, actor_id=actor, action=action,
                                  expected_version=version, command_key=payload.command_key))
    db.execute(update(task).where(task.c.id == task_id).values(
        status=target, version=row.version + 1, lease_owner=None, lease_expires_at=None,
        next_retry_at=None, error_code=None, retry_count=0 if action == 'retries' else row.retry_count,
        finished_at=collect.now() if target == 'STOPPED' else None))
    if target == 'STOPPED':
        job = t['collection_job']
        db.execute(update(job).where(job.c.task_id == task_id).values(page_data=None))
    updated = find(db, task_id)
    audit(db, updated, actor, action.upper())
    return view(updated)
