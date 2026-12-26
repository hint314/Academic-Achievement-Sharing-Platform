"""从已核验的 OpenAlex 快照筛选真实论文，按批上传 OBS 并向 MySQL 增量写入。"""
import argparse
from collections import Counter
from contextlib import contextmanager
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys
import time
import uuid

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app import quality
from app.collect import ensure_context, now, raw_evidence
from app.db import engine, tables
from collect_papers import exclusion, project
from openalex_publish import publish, unseen, RULE
from verify_cloud import check_committed, verify_objects

CHUNK = 1000


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


class Archive:
    def __init__(self, client, bucket):
        self.client = client
        self.bucket = bucket

    def get(self, key):
        result = self.client.getObject(self.bucket, key, loadStreamInMemory=True)
        check(result.status == 200, f'OBS GET {result.status}')
        return bytes(result.body.buffer)

    def put(self, key, packed):
        result = self.client.putContent(self.bucket, key, packed)
        check(200 <= result.status < 300, f'OBS PUT {result.status}')

    def store(self, batch):
        body = b''.join(payload.encode('utf-8') + b'\n' for _, (payload, _) in batch)
        packed = gzip.compress(body, compresslevel=5, mtime=0)
        key = 'raw/openalex/' + hashlib.sha256(packed).hexdigest() + '.jsonl.gz'
        self.put(key, packed)
        check(self.get(key) == packed, 'OBS 读回不一致')
        return f'obs://{self.bucket}/{key}', len(packed)


def candidate(raw, part, line, year):
    try:
        source = json.loads(raw)
        reason = exclusion(source)
        if reason:
            return None, reason
        # 固定已有采集字段，原始证据保留快照分片和原行号。
        work = project(source, part, line)
        work = quality.decode_record(json.dumps(work, ensure_ascii=False).encode('utf-8'))
        quality.validate_metadata(work)
        for a in work['authorships']:
            if not re.fullmatch(r'https://openalex.org/A\d+', a['author']['id']):
                return None, '作者标识'
            for org in a['institutions']:
                if (not re.fullmatch(r'https://openalex.org/I\d+', org['id'])
                        or len(org['type']) > 60 or len(org['country_code']) > 100):
                    return None, '机构标识'
        cleaned, row = quality.clean_record(work, 'openalex', year)
        if row['status'] != 'PASSED':
            return None, row['status']
        return (cleaned, raw_evidence(work)), None
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        return None, '格式异常'


@contextmanager
def exclusive():
    with engine().connect() as lock:
        check(lock.exec_driver_sql("SELECT GET_LOCK('aasp.openalex.bulk', 0)").scalar() == 1,
              '有其他批量采集正在运行')
        try:
            yield
        finally:
            lock.exec_driver_sql("SELECT RELEASE_LOCK('aasp.openalex.bulk')")


def task_state(t, run, params, archive, stream):
    task = t['ingestion_task']
    with engine().begin() as db:
        actor, source = ensure_context(db, t)
        row = db.execute(select(task).where(task.c.run_id == run).with_for_update()).first()
        if row:
            check(row.source_id == source and row.parameters == params, '不能更换同一批次的数据或参数')
            if row.status == 'SUCCEEDED':
                return None, row.checkpoint
            check(row.status in ('FAILED', 'PAUSED', 'RUNNING'), '任务不可续跑')
            tid, point = row.id, row.checkpoint
            check(row.requested_by == actor, '导入任务操作者已变更')
            refs = check_committed(db, tid, run, point)
        else:
            point = dict(line=0, published=0, total=params['target'], compressed=0,
                         batches=0, excluded={}, dedup={})
            tid = db.execute(task.insert().values(
                source_id=source, run_id=run, requested_by=actor, status='RUNNING',
                parameters=params, started_at=now(), heartbeat_at=now(), checkpoint=point,
                progress={'published': 0})).inserted_primary_key[0]
    if row:
        # 独占锁仍在，回读对象和重走快照时释放数据库事务及行锁。
        verify_objects(archive, refs, point=point, part=params['part'], stream=stream)
        with engine().begin() as db:
            current = db.execute(select(task).where(task.c.id == tid).with_for_update()).one()
            check(current == row, '核验期间任务已变更')
            db.execute(task.update().where(task.c.id == tid).values(
                status='RUNNING', error_code=None, finished_at=None, heartbeat_at=now()))
    return (actor, source, tid, run), point


def record(db, task, tid, point, state, error=None):
    result = db.execute(task.update().where(task.c.id == tid, task.c.status == 'RUNNING').values(
        checkpoint=point, heartbeat_at=now(), status=state, progress={'published': point['published']},
        version=task.c.version + 1, error_code=error,
        finished_at=now() if state in ('FAILED', 'SUCCEEDED') else None))
    check(result.rowcount == 1, '任务状态已变更')


def process(stream, params, run, archive, until, batch_size=CHUNK):
    check(batch_size > 0 and 1 <= until <= params['target'], '批次大小或停止位置无效')
    t = tables()
    task = t['ingestion_task']
    with exclusive():
        stream = iter(stream)
        ctx, point = task_state(t, run, params, archive, stream)
        if ctx is None:
            return point
        actor, source, tid, _ = ctx
        print('task', tid, run, 'resume', point['line'], flush=True)
        try:
            year = params['year']
            excluded = Counter(point['excluded'])
            dedup = Counter(point.get('dedup', {}))
            # 老检查点只有合计，保留原数，不推测历史重复原因。
            if 'dedup' not in point and excluded['已有来源或DOI']:
                dedup['legacy'] = excluded['已有来源或DOI']
            # 重放校验已将迭代器推进至最后一条已提交证据。
            lines = enumerate(stream, point['line'] + 1)
            while point['published'] < until:
                started = time.monotonic()
                wanted = min(batch_size, until - point['published'])
                batch = []
                batch_ids, batch_dois = set(), set()
                exhausted = False
                line = point['line']
                while len(batch) < wanted and not exhausted:
                    chunk = []
                    while len(chunk) < wanted - len(batch):
                        item = next(lines, None)
                        if item is None:
                            # 仅多片编排允许不足额结束。原单片入口仍要求凑满当前批。
                            check(params.get('finish_at_eof') is True, '分片可用记录不足，已保留上个检查点')
                            exhausted = True
                            break
                        line, raw = item
                        pair, reason = candidate(raw, params['part'], line, year)
                        if reason:
                            excluded[reason] += 1
                        else:
                            chunk.append(pair)
                    if chunk:
                        with engine().connect() as db:
                            batch.extend(unseen(db, t, source, chunk, batch_ids, batch_dois, dedup))
                excluded['已有来源或DOI'] = sum(dedup.values())
                uri, size = archive.store(batch) if batch else (None, 0)
                following = dict(point, published=point['published'] + len(batch), line=line,
                                 compressed=point['compressed'] + size, batches=point['batches'] + int(bool(batch)),
                                 excluded=dict(excluded), dedup=dict(dedup))
                if exhausted:
                    # 末尾可能全是重复或不合格行，扫描位置和末条入库证据的位置分别保留。
                    following['exhausted'] = True
                    following['last_evidence_line'] = batch[-1][0]['snapshot']['line'] if batch else point['line']
                final = exhausted or following['published'] == params['target']
                with engine().begin() as db:
                    db.exec_driver_sql("SET SESSION sql_mode='STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION'")
                    check(ensure_context(db, t) == (actor, source), '来源已变更')
                    if batch:
                        publish(db, t, ctx, batch, uri)
                    record(db, task, tid, following, 'SUCCEEDED' if final else 'RUNNING')
                point = following
                print('committed', point['published'], 'line', line, 'gzip', size,
                      'seconds', round(time.monotonic() - started, 2), flush=True)
                if final:
                    return point
            if point['published'] < params['target']:
                with engine().begin() as db:
                    record(db, task, tid, point, 'PAUSED')
            return point
        except Exception as err:
            # 仅修改状态，不用内存中的旧游标覆盖可能已经提交的检查点。
            with engine().begin() as db:
                db.execute(task.update().where(task.c.id == tid, task.c.status == 'RUNNING').values(
                    status='FAILED', error_code=type(err).__name__[:60], finished_at=now()))
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--part', required=True)
    parser.add_argument('--directory', type=Path, default=Path.cwd())
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--run', type=uuid.UUID, required=True)
    parser.add_argument('--bucket', required=True)
    parser.add_argument('--target', type=int, default=100000)
    parser.add_argument('--until', type=int)
    args = parser.parse_args()
    stop = args.target if args.until is None else args.until
    check(1 <= stop <= args.target <= 100000, '数量超出单次试验范围')
    check(re.fullmatch(r'updated_date=\d{4}-\d{2}-\d{2}/part_\d+\.gz', args.part), '分片路径无效')
    source = args.directory / args.part.replace('/', '_')
    with source.open('rb') as f:
        check(hashlib.file_digest(f, 'sha256').hexdigest() == args.sha256, '快照内容已变化')
    params = dict(part=args.part, sha256=args.sha256, target=args.target,
                  year=now().year, bucket=args.bucket, rule_version=RULE, mode='snapshot-obs-v1')
    from obs import ObsClient
    client = ObsClient(server='https://obs.cn-north-4.myhuaweicloud.com', security_provider_policy='ECS',
                       ssl_verify='/etc/ssl/certs/ca-certificates.crt', timeout=30, max_retry_count=2)
    try:
        with gzip.open(source, 'rb') as stream:
            print(json.dumps(process(stream, params, str(args.run), Archive(client, args.bucket), stop),
                             ensure_ascii=False))
    finally:
        client.close()


if __name__ == '__main__':
    main()
