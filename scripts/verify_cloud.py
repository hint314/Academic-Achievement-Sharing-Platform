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
from collect_papers import project


def require(ok, key):
    if not ok:
        raise ValueError(key)


def verify_objects(archive, rows, *, point=None, part=None, stream=None):
    """带检查点时按入库顺序核验原分片行号，续跑时同步消费已提交的输入前缀。"""
    files = count = compressed = unpacked = 0
    last_line = 0
    if point is None:
        rows = sorted(rows, key=itemgetter(0))
    for uri, group in itertools.groupby(rows, itemgetter(0)):
        prefix = f'obs://{archive.bucket}/'
        require(uri.startswith(prefix + 'raw/openalex/'), '证据桶不符')
        key = uri[len(prefix):]
        try:
            body = archive.get(key)
        except KeyError as exc:
            raise ValueError('OBS 证据对象缺失') from exc
        require(key == 'raw/openalex/' + hashlib.sha256(body).hexdigest() + '.jsonl.gz', 'OBS 对象摘要错误')
        lines = gzip.decompress(body).splitlines()
        refs = sorted(group, key=itemgetter(1))
        require(len(lines) == len(refs), '证据条数不符')
        for pos, (raw, ref) in enumerate(zip(lines, refs, strict=True), 1):
            require(pos == ref[1] and hashlib.sha256(raw).hexdigest() == ref[2], '证据行号或摘要不符')
            work = json.loads(raw)
            require(work['id'] == ref[3], '来源 ID 不符')
            if point is not None:
                origin = work.get('snapshot', {})
                line = origin.get('line')
                require(origin.get('part') == part, '证据分片不符')
                require(type(line) is int and last_line < line <= point['line'], '快照原始行号不符')
                if stream is not None:
                    source = next(itertools.islice(stream, line - last_line - 1, None), None)
                    require(source is not None, '快照长度不足')
                    expected = project(json.loads(source), part, line, legacy='abstract_inverted_index' not in work)
                    require(expected == work, '快照与已提交证据不一致')
                last_line = line
        files += 1
        count += len(lines)
        compressed += len(body)
        unpacked += sum(len(line) + 1 for line in lines)
    if point is not None:
        if point.get('exhausted') is True:
            require(last_line == point['last_evidence_line'], '末条存证与检查点不符')
            if stream is not None:
                require(last_line + sum(1 for _ in stream) == point['line'], '分片末行与检查点不符')
        else:
            require(last_line == point['line'], '快照末行与检查点不符')
        require(count == point['published'] and files == point['batches']
                and compressed == point['compressed'], '批次统计不一致')
    return dict(files=files, records=count, compressed=compressed, raw=unpacked)


def check_counters(point, target):
    def valid(value):
        return type(value) is int and value >= 0

    require(isinstance(point, dict) and all(valid(point.get(key)) for key in
            ('line', 'published', 'total', 'compressed', 'batches')),
            '检查点计数无效')
    require(point['published'] <= point['total'] == target, '检查点目标数量不符')
    if 'exhausted' in point or 'last_evidence_line' in point:
        require(point.get('exhausted') is True and point['published'] < target
                and valid(point.get('last_evidence_line'))
                and point['last_evidence_line'] <= point['line'], '分片耗尽位置无效')
    excluded = point.get('excluded')
    require(isinstance(excluded, dict) and all(map(valid, excluded.values())), '筛选计数无效')
    require(point['published'] + sum(excluded.values()) == point['line'], '筛选数量不平')
    if 'dedup' in point:
        dedup = point['dedup']
        keys = {'cross_batch_source', 'cross_batch_doi', 'within_batch_source', 'within_batch_doi', 'legacy'}
        require(isinstance(dedup, dict) and dedup.keys() <= keys and all(map(valid, dedup.values())),
                '去重明细无效')
        require(sum(dedup.values()) == excluded.get('已有来源或DOI', 0), '去重明细与合计不符')


def check_committed(db, tid, run, point):
    """重放前及最终验收共用，核对最后一次事务提交的检查点。"""
    sql = db.exec_driver_sql
    actor, source, params, progress, status = sql("""
        SELECT requested_by,source_id,parameters,progress,status FROM ingestion_task WHERE id=%s AND run_id=%s
    """, (tid, run)).one()
    params = json.loads(params)
    check_counters(point, params['target'])
    if point.get('exhausted'):
        require(params.get('finish_at_eof') is True and status == 'SUCCEEDED', '未完成任务不能声明分片耗尽')
    expected = point['published']
    require(json.loads(progress)['published'] == expected, '任务进度与检查点不符')
    # 当前来源可由其他任务更新。依照本次修订核对证据，先独立计数以免内连接漏掉多写的版本。
    versions = sql("""
        SELECT COUNT(*), COUNT(DISTINCT source_record_id)
          FROM source_record_revision WHERE task_id=%s OR run_id=%s
    """, (tid, run)).one()
    require(tuple(versions) == (expected, expected), '来源版本数量与检查点不符')
    orphan = sql("""
        SELECT 1 FROM source_record r
         WHERE r.task_id=%s AND NOT EXISTS (
               SELECT 1 FROM source_record_revision v
                WHERE v.source_record_id=r.id AND v.task_id=r.task_id AND v.run_id=%s)
         LIMIT 1
    """, (tid, run)).first()
    require(orphan is None, '来源记录缺少本批版本')
    counts = sql("""
        SELECT COUNT(*), COUNT(DISTINCT a.id), COUNT(DISTINCT a.canonical_key),
               COUNT(DISTINCT r.external_id), COUNT(DISTINCT v.raw_object_key),
               COUNT(DISTINCT SUBSTRING_INDEX(v.raw_object_key,'#L',1)),
               COALESCE(SUM(JSON_LENGTH(h.snapshot,'$.authorships')),0)
          FROM source_record_revision v
          JOIN source_record r ON r.id=v.source_record_id AND r.source_id=%s
          JOIN achievement_source s ON s.source_record_id=r.id
          JOIN achievement a ON a.id=s.achievement_id
          JOIN etl_record_result e ON e.source_revision_id=v.id AND e.achievement_id=a.id
          JOIN achievement_revision h ON h.achievement_id=a.id AND h.aggregate_version=1
          JOIN outbox_event o ON o.achievement_id=a.id AND o.aggregate_version=1
          JOIN research_field f ON f.id=a.primary_field_id
         WHERE v.task_id=%s AND v.run_id=%s AND e.status='PASSED'
           AND EXISTS (SELECT 1 FROM source_record_revision current_v
                        WHERE current_v.source_record_id=r.id AND current_v.task_id=r.task_id
                          AND current_v.id>=v.id AND current_v.content_hash=r.content_hash
                          AND current_v.raw_object_key=r.raw_object_key)
           AND h.snapshot->>'$.source_record_id'=CAST(r.id AS CHAR)
           AND h.snapshot->>'$.source_revision_id'=CAST(v.id AS CHAR)
           AND h.snapshot->>'$.type_details.doi'=a.canonical_key
           AND o.event_type='UPSERT'
           AND a.synthetic=0 AND a.publication_status='PUBLISHED'
    """, (source, tid, run)).one()
    print('joined, unique papers/doi/source/evidence', counts[:5])
    require(counts[:5] == (expected,) * 5, '来源及发布链路不一致')
    require(counts[5] == point['batches'], '存证批数与检查点不符')
    check_audit(db, tid, run, actor, expected)
    check_authors(db, tid, source, expected, counts[6])
    return evidence_rows(db, tid, run, expected)


def check_audit(db, tid, run, actor, expected):
    sql = db.exec_driver_sql
    audit = sql("""
        SELECT COUNT(*), COUNT(DISTINCT v.source_record_id)
          FROM audit_log l
          LEFT JOIN achievement_source s ON s.achievement_id=l.entity_id
             AND l.entity_type='achievement' AND l.result='SUCCESS' AND l.actor_id=%s
             AND l.details->>'$.source_record_id'=CAST(s.source_record_id AS CHAR)
          LEFT JOIN source_record_revision v ON v.source_record_id=s.source_record_id AND v.task_id=%s
         WHERE l.trace_id=%s AND l.action='IMPORT'
    """, (actor, tid, run)).one()
    require(tuple(audit) == (expected, expected), '导入审计数量、操作者或来源不一致')


def check_authors(db, tid, source, expected, authorships):
    sql = db.exec_driver_sql
    counts = sql("""
        SELECT COUNT(DISTINCT a.achievement_id), COUNT(DISTINCT a.id),
               COUNT(DISTINCT a.scholar_id), COUNT(DISTINCT ci.institution_id), COUNT(*),
               COUNT(i.scholar_id), COUNT(p.id), COUNT(ci.institution_id)
          FROM source_record_revision v JOIN achievement_source s ON s.source_record_id=v.source_record_id
          JOIN achievement_revision h ON h.achievement_id=s.achievement_id AND h.aggregate_version=1
          JOIN achievement_scholar a ON a.achievement_id=s.achievement_id AND a.relation_role='AUTHOR'
          LEFT JOIN scholar_identifier i ON i.scholar_id=a.scholar_id AND i.source_id=%s
             AND i.external_id=a.evidence_source->>'$.author_id'
             AND i.external_id=JSON_UNQUOTE(JSON_EXTRACT(h.snapshot,
                 CONCAT('$.authorships[',a.author_order-1,'].author.id')))
             AND CAST(a.raw_name AS BINARY)=CAST(JSON_UNQUOTE(JSON_EXTRACT(h.snapshot,
                 CONCAT('$.authorships[',a.author_order-1,'].author.display_name'))) AS BINARY)
          LEFT JOIN scholar_portal p ON p.scholar_id=a.scholar_id
          LEFT JOIN contribution_institution ci ON ci.contribution_id=a.id
         WHERE v.task_id=%s
    """, (source, tid)).one()
    print('papers, authorships, scholars, institutions, affiliations', counts[:5])
    require(counts[0] == expected and counts[1] == authorships and counts[5:] == (counts[4],) * 3,
            '作者身份、顺序或机构关联不一致')


def evidence_rows(db, tid, run, expected):
    rows = []
    for key, digest, external in db.exec_driver_sql("""
        SELECT v.raw_object_key,v.content_hash,r.external_id
          FROM source_record_revision v JOIN source_record r ON r.id=v.source_record_id
         WHERE v.task_id=%s AND v.run_id=%s ORDER BY v.id
    """, (tid, run)):
        uri, _, line = key.rpartition('#L')
        require(uri and line.isascii() and line.isdecimal() and not line.startswith('0'), '证据行号无效')
        rows.append((uri, int(line), digest, external))
    require(len(rows) == expected, '原始记录数量不符')
    return rows


def report(db, run, expected):
    sql = db.exec_driver_sql
    tid, status, point = sql('SELECT id,status,checkpoint FROM ingestion_task WHERE run_id=%s', (run,)).one()
    point = json.loads(point)
    print('task', tid, status, point)
    require(point['published'] == expected and status in ('SUCCEEDED', 'PAUSED'), '任务尚未完成指定数量')
    rows = check_committed(db, tid, run, point)
    sql('SET SESSION information_schema_stats_expiry=0')
    print('schema bytes (data, index)', tuple(sql("""
        SELECT SUM(data_length), SUM(index_length) FROM information_schema.tables WHERE table_schema=database()
    """).one()))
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
        part = db.exec_driver_sql("SELECT parameters->>'$.part' FROM ingestion_task WHERE run_id=%s",
                                  (str(args.run),)).scalar_one()
    client = ObsClient(server='https://obs.cn-north-4.myhuaweicloud.com', security_provider_policy='ECS',
                       ssl_verify='/etc/ssl/certs/ca-certificates.crt', timeout=30, max_retry_count=2)
    try:
        stats = verify_objects(Archive(client, args.bucket), rows, point=point, part=part)
        print('verified', stats)
    finally:
        client.close()
