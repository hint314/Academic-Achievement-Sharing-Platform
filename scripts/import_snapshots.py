"""按 snapshot-report.json 顺序补足新增论文额度，复用单片导入和逐行核验。

命令行只操作本机隔离测试库及内存对象。调用 run() 时同一运行需复用同一存储。
"""
import argparse
from collections import Counter
from contextlib import contextmanager
import gzip
import hashlib
import json
from pathlib import Path
import uuid

from sqlalchemy import case, func, select

import cloud_collect as bulk
from app.db import engine, tables
from app.main import public_condition
from fetch_snapshot import PART
from verify_cloud import check_committed, check_counters, require, verify_objects


class MemoryArchive(bulk.Archive):
    """本地演示也走原有的压缩、按摘要命名、存后读回路径。"""

    def __init__(self):
        super().__init__(None, 'local-test')
        self.objects = {}

    def put(self, key, packed):
        self.objects[key] = packed

    def get(self, key):
        return self.objects[key]


def read_parts(directory):
    report = json.loads((directory / 'snapshot-report.json').read_bytes())
    files = report.get('files') if isinstance(report, dict) else None
    require(isinstance(files, list) and files, '缺少已下载的分片')
    seen = set()
    for item in files:
        require(isinstance(item, dict) and type(item.get('size')) is int and item['size'] > 0
                and isinstance(item.get('sha256'), str), '分片缺少长度或摘要')
        part = item.get('part')
        require(isinstance(part, str) and PART.fullmatch(part)
                and item.get('file') == part.replace('/', '_'), '分片路径无效')
        require(part not in seen, '清单中分片重复')
        seen.add(part)
    return files


@contextmanager
def open_part(directory, item):
    path = directory / item['file']
    with path.open('rb') as data:
        require(path.stat().st_size == item['size'] and
                hashlib.file_digest(data, 'sha256').hexdigest() == item['sha256'], '分片长度或摘要不符')
        data.seek(0)
        with gzip.GzipFile(fileobj=data) as stream:
            yield stream


def group_tasks(run_id):
    task = tables()['ingestion_task']
    with engine().connect() as db:
        return db.execute(select(task).where(task.c.parameters['group_run'].as_string() == str(run_id))
                          .order_by(task.c.id)).all()


def counts(db, runs):
    """按本组来源修订关联成果，排除库内原有数据和其他任务。"""
    t = tables()
    paper, rev = t['achievement'], t['source_record_revision']
    raw, link = t['source_record'].alias(), t['achievement_source'].alias()
    chain = rev.join(raw, rev.c.source_record_id == raw.c.id).join(
        link, link.c.source_record_id == raw.c.id).join(paper, link.c.achievement_id == paper.c.id)
    doi, sources, evidence, public = db.execute(select(
        func.count(paper.c.canonical_key.distinct()), func.count(raw.c.external_id.distinct()),
        func.count(rev.c.raw_object_key.distinct()),
        func.count(case((public_condition(t), paper.c.id)).distinct())
    ).select_from(chain).where(rev.c.run_id.in_(runs))).one()
    return dict(unique_doi=doi, unique_sources=sources, evidence_rows=evidence, public=public)


def check_part(row, archive, stream):
    """即使子任务已经成功，切到下一片前也要核对历史修订、原片与对象。"""
    with engine().connect() as db:
        refs = check_committed(db, row.id, row.run_id, row.checkpoint)
    stream.seek(0)
    verify_objects(archive, refs, point=row.checkpoint, part=row.parameters['part'], stream=stream)


def reconcile(rows):
    """只读汇总已提交数据。失败后传入 group_tasks(run_id)，不把未引用对象计入存证。"""
    require(rows, '未找到分片任务')
    first = rows[0].parameters
    target = first['group_target']
    published = 0
    parts = []
    dedup, excluded = Counter(), Counter()
    for index, row in enumerate(rows):
        params, point = row.parameters, row.checkpoint
        require(params['group_run'] == first['group_run'] and params['group_target'] == target
                and params['target'] == target - published, '分片剩余额度不一致')
        check_counters(point, params['target'])
        require(row.progress['published'] == point['published'], '任务进度与检查点不符')
        if index < len(rows) - 1:
            require(row.status == 'SUCCEEDED' and point.get('exhausted'), '前一分片尚未耗尽')
        published += point['published']
        dedup.update(point['dedup'])
        excluded.update(point['excluded'])
        parts.append(dict(run_id=row.run_id, task_id=row.id, part=params['part'], status=row.status,
                          line=point['line'], last_evidence_line=point.get('last_evidence_line', point['line']),
                          published=point['published'], remaining=target - published, batches=point['batches'],
                          exhausted=point.get('exhausted', False), dedup=point['dedup'], excluded=point['excluded']))
    with engine().connect() as db:
        totals = counts(db, [row.run_id for row in rows])
    require(all(n == published for n in totals.values()), '本组 DOI、来源、存证或公开数量不一致')
    status = rows[-1].status
    if status == 'SUCCEEDED' and published < target:
        status = 'INSUFFICIENT'
    return dict(run_id=first['group_run'], status=status, target=target, published=published,
                remaining=target - published, scanned=sum(p['line'] for p in parts),
                objects=sum(p['batches'] for p in parts), **totals,
                dedup=dict(dedup), excluded=dict(excluded), parts=parts)


def run(directory, run_id, archive, target, *, until=None, batch_size=bulk.CHUNK, year=None):
    """按全局累计新增数暂停和恢复。已使用的分片顺序固定，清单末尾可追加新片。"""
    if isinstance(archive, MemoryArchive):
        url = engine().url
        require(url.host in ('127.0.0.1', 'localhost', '::1') and (url.database or '').startswith('aasp_test_'),
                '内存存证演示只允许使用本机已迁移的 aasp_test_ 隔离库')
    directory = Path(directory)
    group = uuid.UUID(str(run_id))
    run_id = str(group)
    stop = target if until is None else until
    require(type(target) is int and type(stop) is int and 1 <= stop <= target, '目标或暂停位置无效')
    require(type(batch_size) is int and 1 <= batch_size <= bulk.CHUNK, '批次大小无效')
    files = read_parts(directory)
    prior = group_tasks(run_id)
    require(len(prior) <= len(files), '清单缺少已使用的分片')
    if year is None:
        year = prior[0].parameters['year'] if prior else bulk.now().year
    if prior:
        require(reconcile(prior)['published'] <= stop, '暂停位置早于已提交数量')

    published = 0
    rows = []
    for index, item in enumerate(files):
        # 子运行号只由总运行号和片序决定，不能靠换文件名或重排绕过参数校验。
        child = str(uuid.uuid5(group, f'openalex:{index}'))
        params = dict(group_run=run_id, group_target=target, part=item['part'], sha256=item['sha256'],
                      target=target - published, year=year, bucket=archive.bucket, rule_version=bulk.RULE,
                      batch_size=batch_size, finish_at_eof=True, mode='snapshot-parts-v1')
        row = prior[index] if index < len(prior) else None
        if row:
            require(row.run_id == child and row.parameters == params, '不能更换已使用的分片、顺序或运行参数')
        elif published >= stop:
            break
        with open_part(directory, item) as stream:
            if not row or (row.status != 'SUCCEEDED' and published + row.checkpoint['published'] < stop):
                bulk.process(stream, params, child, archive, stop - published, batch_size=batch_size)
                task = tables()['ingestion_task']
                with engine().connect() as db:
                    row = db.execute(select(task).where(task.c.run_id == child)).one()
            check_part(row, archive, stream)
        point = row.checkpoint
        published += point['published']
        require(published <= target, '本组提交数量超过目标')
        if row.status == 'SUCCEEDED':
            require(published == target or point.get('exhausted'), '未达到目标且分片未耗尽')
        else:
            require(row.status == 'PAUSED' and published == stop, '分片未完成，不能切换')
        rows.append(row)
    return reconcile(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True, help='已有分片和 snapshot-report.json 所在目录')
    parser.add_argument('--run', type=uuid.UUID, required=True)
    parser.add_argument('--target', type=int, required=True)
    parser.add_argument('--pause-at', type=int, help='本次演示先停在累计新增数量，再自动续跑')
    parser.add_argument('--batch-size', type=int, default=bulk.CHUNK)
    args = parser.parse_args()
    archive = MemoryArchive()
    stops = [args.target, args.target]
    if args.pause_at is not None:
        stops.insert(0, args.pause_at)
    for stop in stops:
        try:
            report = run(args.directory, args.run, archive, args.target, until=stop, batch_size=args.batch_size)
        except (OSError, ValueError) as error:
            parser.error(str(error))
        print(json.dumps(report, ensure_ascii=False))
        if report['status'] == 'INSUFFICIENT':
            return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
