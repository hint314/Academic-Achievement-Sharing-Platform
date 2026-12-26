"""三阶段 4 号。使用本地 gzip 分片、隔离 MySQL 和内存对象存储。"""
import gzip
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.db import engine
from test_cloud_collect import sample

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import import_snapshots as snapshots


def write_parts(directory, *streams):
    files = []
    for index, lines in enumerate(streams, 1):
        part = f'updated_date=2026-10-08/part_{index:04}.gz'
        name = part.replace('/', '_')
        data = gzip.compress(b''.join(line + b'\n' for line in lines), mtime=0)
        (directory / name).write_bytes(data)
        files.append(dict(part=part, file=name, sha256=hashlib.sha256(data).hexdigest(), size=len(data)))
    (directory / 'snapshot-report.json').write_text(json.dumps(dict(files=files)), encoding='utf-8')
    return files


def check_database(run, archive, expected, objects):
    rows = snapshots.group_tasks(run)
    with engine().connect() as db:
        totals = snapshots.counts(db, [r.run_id for r in rows])
        assert totals == dict(unique_doi=expected, unique_sources=expected, evidence_rows=expected, public=expected)
        for table in ('source_record', 'source_record_revision', 'achievement', 'achievement_source',
                      'achievement_revision', 'etl_record_result', 'audit_log', 'outbox_event'):
            assert db.exec_driver_sql('SELECT COUNT(*) FROM ' + table).scalar_one() == expected, table
    assert len(archive.objects) == objects
    print('对账', run, totals, '内存对象', objects)
    return rows


def test_resume_500_after_storing_object_and_rolling_back(fresh_mysql, tmp_path, monkeypatch):
    files = write_parts(tmp_path, (sample(i) for i in range(1, 301)),
                        (sample(i) for i in range(201, 501)))
    run = str(uuid.uuid4())
    archive = snapshots.MemoryArchive()

    def load(until=None):
        return snapshots.run(tmp_path, run, archive, 500, until=until, batch_size=128)

    paused = load(50)
    assert (paused['status'], paused['published'], paused['remaining']) == ('PAUSED', 50, 450)
    assert paused['parts'][0]['line'] == 50
    check_database(run, archive, 50, 1)
    assert load(50) == paused
    publish = snapshots.bulk.publish

    def fail_second_part(db, tables, ctx, batch, uri):
        publish(db, tables, ctx, batch, uri)
        if batch[0][0]['snapshot']['part'] == files[1]['part']:
            # 第一片已经提交。第二片的对象也已读回，在同一数据库事务内制造真实的主键冲突。
            db.exec_driver_sql('INSERT INTO achievement SELECT * FROM achievement LIMIT 1')

    with monkeypatch.context() as patch:
        patch.setattr(snapshots.bulk, 'publish', fail_second_part)
        with pytest.raises(IntegrityError) as error:
            load()
        assert error.value.orig.args[0] == 1062

    before = check_database(run, archive, 300, 4)
    assert [row.status for row in before] == ['SUCCEEDED', 'FAILED']
    failed = snapshots.reconcile(before)
    assert (failed['status'], failed['remaining'], failed['objects']) == ('FAILED', 200, 3)
    assert failed['parts'][1]['last_evidence_line'] == 0
    assert [row.checkpoint['line'] for row in before] == [300, 0]
    assert [row.checkpoint['batches'] for row in before] == [3, 0]
    stored = archive.objects.copy()
    engine().dispose()
    done = load()
    assert (done['status'], done['published'], done['remaining'], done['scanned']) == ('SUCCEEDED', 500, 0, 600)
    assert done['dedup'] == {'cross_batch_source': 100}
    assert [p['published'] for p in done['parts']] == [300, 200]
    assert [p['remaining'] for p in done['parts']] == [200, 0]
    assert [p['exhausted'] for p in done['parts']] == [True, False]
    assert [p['run_id'] for p in done['parts']] == [row.run_id for row in before]
    assert all(archive.objects[key] == value for key, value in stored.items())
    committed = check_database(run, archive, 500, 5)
    assert done['objects'] == 5
    assert done['evidence_rows'] == done['unique_doi'] == done['unique_sources'] == done['public'] == 500
    positions = []
    for packed in archive.objects.values():
        for raw in gzip.decompress(packed).splitlines():
            origin = json.loads(raw)['snapshot']
            positions.append((origin['part'], origin['line']))
    assert positions == ([(files[0]['part'], i) for i in range(1, 301)] +
                         [(files[1]['part'], i) for i in range(101, 301)])

    stored = archive.objects.copy()
    monkeypatch.setattr(archive, 'put', lambda *_: pytest.fail('完成后重放不应重复存证'))
    assert load() == done
    assert check_database(run, archive, 500, 5) == committed
    assert archive.objects == stored
    print('重放通过', json.dumps(done, ensure_ascii=False))


def test_interrupt_after_50_resumes_at_committed_position(fresh_mysql, tmp_path, monkeypatch):
    write_parts(tmp_path, (sample(i) for i in range(1, 301)), (sample(i) for i in range(201, 501)))
    run, archive = str(uuid.uuid4()), snapshots.MemoryArchive()
    store = archive.store

    def interrupt(batch):
        if archive.objects:
            raise KeyboardInterrupt
        return store(batch)

    with monkeypatch.context() as patch:
        patch.setattr(archive, 'store', interrupt)
        with pytest.raises(KeyboardInterrupt):
            snapshots.run(tmp_path, run, archive, 500, batch_size=50)
    first, = check_database(run, archive, 50, 1)
    assert first.status == 'RUNNING' and first.checkpoint['line'] == 50
    assert snapshots.reconcile([first])['remaining'] == 450
    engine().dispose()
    done = snapshots.run(tmp_path, run, archive, 500, batch_size=50)
    assert done['published'] == 500 and done['parts'][0]['task_id'] == first.id
    assert done['dedup'] == {'cross_batch_source': 100}
    assert snapshots.run(tmp_path, run, archive, 500, batch_size=50) == done
    check_database(run, archive, 500, 10)


def test_empty_filtered_and_duplicate_tails_then_append(fresh_mysql, tmp_path):
    run, archive = str(uuid.uuid4()), snapshots.MemoryArchive()
    duplicate = sample(9).replace(b'abc9', b'ABC1')
    first = [b'bad', sample(1), sample(1), duplicate]
    second = [sample(1), duplicate, b'bad']
    write_parts(tmp_path, first, [], second)
    short = snapshots.run(tmp_path, run, archive, 3)
    assert (short['status'], short['remaining'], short['objects']) == ('INSUFFICIENT', 2, 1)
    assert [(p['line'], p['last_evidence_line']) for p in short['parts']] == [(4, 2), (0, 0), (3, 0)]
    assert short['dedup'] == {'within_batch_source': 1, 'within_batch_doi': 1,
                              'cross_batch_source': 1, 'cross_batch_doi': 1}
    assert short['excluded'] == {'已有来源或DOI': 4, '格式异常': 2}
    assert snapshots.run(tmp_path, run, archive, 3) == short
    write_parts(tmp_path, first, [], second, [sample(2), sample(3), sample(4)])
    done = snapshots.run(tmp_path, run, archive, 3)
    assert done['parts'][:3] == short['parts']
    assert done['parts'][-1]['line'] == 2 and done['scanned'] == 9
    assert done['status'] == 'SUCCEEDED' and done['remaining'] == 0
    check_database(run, archive, 3, 2)


def test_changed_inputs_or_missing_evidence_stop_before_next_write(fresh_mysql, tmp_path):
    run, archive = str(uuid.uuid4()), snapshots.MemoryArchive()
    files = write_parts(tmp_path, [sample(1)], [sample(2), sample(3)])
    paused = snapshots.run(tmp_path, run, archive, 3, until=2)
    assert paused['status'] == 'PAUSED' and paused['parts'][1]['line'] == 1
    before = check_database(run, archive, 2, 2)
    with pytest.raises(ValueError, match='运行参数'):
        snapshots.run(tmp_path, run, archive, 4)
    with pytest.raises(ValueError, match='早于'):
        snapshots.run(tmp_path, run, archive, 3, until=1)
    key = next(iter(archive.objects))
    packed = archive.objects.pop(key)
    with pytest.raises(ValueError, match='证据对象缺失'):
        snapshots.run(tmp_path, run, archive, 3)
    archive.objects[key] = packed
    (tmp_path / files[1]['file']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='摘要不符'):
        snapshots.run(tmp_path, run, archive, 3)
    write_parts(tmp_path, [sample(2)], [sample(1), sample(3)])
    with pytest.raises(ValueError, match='不能更换'):
        snapshots.run(tmp_path, run, archive, 3)
    assert check_database(run, archive, 2, 2) == before
    write_parts(tmp_path, [sample(1)], [sample(2), sample(3)])
    assert snapshots.run(tmp_path, run, archive, 3)['public'] == 3


def test_only_reconcile_current_run_and_require_public_access(fresh_mysql, tmp_path):
    archive = snapshots.MemoryArchive()
    write_parts(tmp_path, [sample(1), sample(2)])
    snapshots.run(tmp_path, uuid.uuid4(), archive, 1)
    run = uuid.uuid4()
    done = snapshots.run(tmp_path, run, archive, 1)
    assert done['dedup'] == {'cross_batch_source': 1}
    assert done['objects'] == done['unique_doi'] == done['unique_sources'] == done['public'] == 1
    with engine().begin() as db:
        db.exec_driver_sql("UPDATE data_source SET license_status='DENIED'")
    with pytest.raises(ValueError, match='公开数量'):
        snapshots.run(tmp_path, run, archive, 1)


def test_local_cli_uses_download_report_and_replays(fresh_mysql, tmp_path, monkeypatch, capsys):
    write_parts(tmp_path, [sample(1), sample(2)], [sample(2), sample(3)])
    run = str(uuid.uuid4())
    monkeypatch.setattr(sys, 'argv', ['import_snapshots.py', '--directory', str(tmp_path),
                                      '--run', run, '--target', '3', '--pause-at', '1'])
    assert snapshots.main() == 0
    paused, done, replay = [json.loads(line) for line in capsys.readouterr().out.splitlines()
                            if line.startswith('{')]
    assert paused['remaining'] == 2 and done == replay
    assert done['run_id'] == run and done['published'] == done['public'] == 3


@pytest.mark.parametrize('host,database', [('localhost', 'aasp_local'), ('example.invalid', 'aasp_test_demo')])
def test_memory_archive_requires_local_test_schema(tmp_path, monkeypatch, host, database):
    url = SimpleNamespace(host=host, database=database)
    monkeypatch.setattr(snapshots, 'engine', lambda: SimpleNamespace(url=url))
    with pytest.raises(ValueError, match='隔离库'):
        snapshots.run(tmp_path, uuid.uuid4(), snapshots.MemoryArchive(), 1)


def test_exhausted_part_must_match_last_evidence_and_scan_line(fresh_mysql, tmp_path):
    archive, run = snapshots.MemoryArchive(), str(uuid.uuid4())
    write_parts(tmp_path, [sample(1), sample(1)])
    assert snapshots.run(tmp_path, run, archive, 2)['status'] == 'INSUFFICIENT'
    with engine().begin() as db:
        db.exec_driver_sql("UPDATE ingestion_task SET checkpoint=JSON_SET(checkpoint,'$.last_evidence_line',2)")
    with pytest.raises(ValueError, match='末条存证'):
        snapshots.run(tmp_path, run, archive, 2)
    with engine().begin() as db:
        db.exec_driver_sql("""UPDATE ingestion_task SET checkpoint=JSON_SET(
            checkpoint,'$.last_evidence_line',1,'$.line',3,'$.excluded.invalid',1)""")
    with pytest.raises(ValueError, match='分片末行'):
        snapshots.run(tmp_path, run, archive, 2)
    assert len(archive.objects) == 1
