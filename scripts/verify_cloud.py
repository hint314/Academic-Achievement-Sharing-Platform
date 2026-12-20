"""独立核验云端批次的来源、关系、OBS 原件和 MySQL 分配空间。"""
import argparse
import gzip
import hashlib
import itertools
import json
from operator import itemgetter
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.db import engine


def require(ok, key):
    if not ok:
        raise ValueError(key)


def verify_objects(archive, rows):
    files = count = compressed = unpacked = 0
    rows = sorted(rows, key=lambda r: r[0])
    for uri, group in itertools.groupby(rows, itemgetter(0)):
        prefix = f'obs://{archive.bucket}/'
        require(uri.startswith(prefix + 'raw/openalex/'), '证据桶不符')
        key = uri[len(prefix):]
        body = archive.get(key)
        require(key == 'raw/openalex/' + hashlib.sha256(body).hexdigest() + '.jsonl.gz', 'OBS 对象摘要错误')
        lines = gzip.decompress(body).splitlines()
        refs = sorted(group, key=itemgetter(1))
        require(len(lines) == len(refs), '证据条数不符')
        for pos, (raw, ref) in enumerate(zip(lines, refs, strict=True), 1):
            require(pos == ref[1] and hashlib.sha256(raw).hexdigest() == ref[2], '证据行号或摘要不符')
            require(json.loads(raw)['id'] == ref[3], '来源 ID 不符')
        files += 1
        count += len(lines)
        compressed += len(body)
        unpacked += sum(len(line) + 1 for line in lines)
    return dict(files=files, records=count, compressed=compressed, raw=unpacked)


def report(db, run, expected):
    sql = db.exec_driver_sql
    tid, status, point = sql('SELECT id,status,checkpoint FROM ingestion_task WHERE run_id=%s', (run,)).one()
    point = json.loads(point)
    print('task', tid, status, point)
    require(point['published'] == expected and status in ('SUCCEEDED', 'PAUSED'), '任务尚未完成指定数量')
    require(expected + sum(point['excluded'].values()) == point['line'], '筛选数量不平')
    counts = sql("""
        SELECT COUNT(*), COUNT(DISTINCT a.id), COUNT(DISTINCT a.canonical_key),
               COUNT(DISTINCT r.external_id), COUNT(DISTINCT r.raw_object_key)
          FROM source_record r
          JOIN source_record_revision v ON v.source_record_id=r.id AND v.task_id=r.task_id
             AND v.content_hash=r.content_hash AND v.raw_object_key=r.raw_object_key
          JOIN achievement_source s ON s.source_record_id=r.id
          JOIN achievement a ON a.id=s.achievement_id
          JOIN etl_record_result e ON e.source_revision_id=v.id AND e.achievement_id=a.id
          JOIN achievement_revision h ON h.achievement_id=a.id AND h.aggregate_version=1
          JOIN outbox_event o ON o.achievement_id=a.id AND o.aggregate_version=1
          JOIN research_field f ON f.id=a.primary_field_id
         WHERE r.task_id=%s AND v.run_id=%s AND e.status='PASSED'
           AND a.synthetic=0 AND a.publication_status='PUBLISHED'
    """, (tid, run)).one()
    print('joined, unique papers/doi/source/evidence', tuple(counts))
    require(tuple(counts) == (expected,) * 5, '来源及发布链路不一致')
    counts = sql("""
        SELECT COUNT(DISTINCT a.achievement_id), COUNT(DISTINCT a.id),
               COUNT(DISTINCT a.scholar_id), COUNT(DISTINCT ci.institution_id), COUNT(*)
          FROM source_record r JOIN achievement_source s ON s.source_record_id=r.id
          JOIN achievement_scholar a ON a.achievement_id=s.achievement_id
          JOIN scholar_portal p ON p.scholar_id=a.scholar_id
          JOIN contribution_institution ci ON ci.contribution_id=a.id
         WHERE r.task_id=%s
    """, (tid,)).one()
    print('papers, authorships, scholars, institutions, affiliations', tuple(counts))
    require(counts[0] == expected, '作者或机构关联缺失')
    require(sql("SELECT COUNT(DISTINCT entity_id) FROM audit_log WHERE trace_id=%s AND action='IMPORT'",
                (run,)).scalar_one() == expected, '审计缺失')
    sql('SET SESSION information_schema_stats_expiry=0')
    print('schema bytes (data, index)', tuple(sql("""
        SELECT SUM(data_length), SUM(index_length) FROM information_schema.tables WHERE table_schema=database()
    """).one()))
    rows = []
    for key, digest, external in sql(
            'SELECT raw_object_key,content_hash,external_id FROM source_record WHERE task_id=%s', (tid,)):
        uri, line = key.rsplit('#L', 1)
        rows.append((uri, int(line), digest, external))
    require(len(rows) == expected, '原始记录数量不符')
    return rows, point


if __name__ == '__main__':
    from cloud_collect import Archive
    from obs import ObsClient
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=uuid.UUID, required=True)
    parser.add_argument('--expected', type=int, required=True)
    parser.add_argument('--bucket', required=True)
    args = parser.parse_args()
    with engine().connect() as db:
        rows, point = report(db, str(args.run), args.expected)
    client = ObsClient(server='https://obs.cn-north-4.myhuaweicloud.com', security_provider_policy='ECS',
                       ssl_verify='/etc/ssl/certs/ca-certificates.crt', timeout=30, max_retry_count=2)
    try:
        stats = verify_objects(Archive(client, args.bucket), rows)
        print('verified', stats)
        require(stats['records'] == args.expected and stats['compressed'] == point['compressed']
                and stats['files'] == point['batches'], '批次统计不一致')
    finally:
        client.close()
