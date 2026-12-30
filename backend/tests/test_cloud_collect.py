"""独立 MySQL 库验证云端采集，OBS 只使用内存替身。"""
import gzip
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app import collect
from app.db import engine, tables

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import cloud_collect as bulk
import fetch_snapshot
from verify_cloud import check_counters, report, verify_objects


def sample(i):
    def named(kind, number):
        return dict(id='https://openalex.org/' + kind + str(number), display_name='name' + str(number))
    author = dict(author=named('A', 7), institutions=[dict(named('I', 10), type='education', country_code='CN')])
    work = dict(named('W', i), title=f'Paper {i}', doi=f'https://doi.org/10.1234/abc{i}', type='article',
                publication_date='2023-01-01', publication_year=2023, authorships=[author],
                primary_topic=dict(named('T', 4), domain=named('domains/', 1), field=named('fields/', 2),
                                   subfield=named('subfields/', 3)), primary_location={'source': named('S', 1)})
    return json.dumps(work).encode()


class FakeClient:
    def __init__(self):
        self.data = {}
        self.corrupt = False

    def putContent(self, bucket, key, data):
        self.data[key] = data
        return SimpleNamespace(status=200)

    def getObject(self, bucket, key, **options):
        return SimpleNamespace(status=200, body=SimpleNamespace(buffer=b'x' if self.corrupt else self.data[key]))


def invoke(client, stream, run, target=3, until=3):
    params = dict(part='snapshot', year=2026, target=target)
    return bulk.process(iter(stream), params, run, bulk.Archive(client, 'example'), until, batch_size=2)


def test_resume_replay_dedup_and_evidence(fresh_mysql):
    client, run = FakeClient(), str(uuid.uuid4())
    duplicate = sample(8).replace(b'abc8', b'abc1')
    stream = [b'bad', sample(1), sample(1), duplicate, sample(2), sample(3)]
    first = invoke(client, stream, run, until=2)
    assert first['published'] == 2 and first['line'] == 5
    assert first['dedup'] == {'within_batch_source': 1, 'within_batch_doi': 1}
    done = invoke(client, stream, run)
    assert done['line'] == 6 and done['excluded']['已有来源或DOI'] == 2
    assert invoke(client, stream, run) == done
    assert len(client.data) == 2
    with engine().connect() as db:
        rows, _ = report(db, run, 3)
        assert verify_objects(bulk.Archive(client, 'example'), rows)['records'] == 3
        for table, count in [('scholar', 1), ('institution', 1), ('achievement', 3), ('audit_log', 3),
                             ('contribution_institution', 3), ('outbox_event', 3), ('achievement_revision', 3)]:
            assert db.exec_driver_sql('SELECT COUNT(*) FROM ' + table).scalar() == count
        for uri, digest, source in db.exec_driver_sql('SELECT raw_object_key,content_hash,external_id FROM source_record'):
            key, line = uri.removeprefix('obs://example/').split('#L')
            raw = gzip.decompress(client.data[key]).splitlines()[int(line) - 1]
            assert hashlib.sha256(raw).hexdigest() == digest
            assert json.loads(raw)['id'] == source
    other = invoke(client, stream + [sample(4)], str(uuid.uuid4()), 1, 1)
    assert other['line'] == 7
    assert other['dedup'] == {'cross_batch_source': 4, 'cross_batch_doi': 1}
    with pytest.raises(RuntimeError, match='不能更换'):
        invoke(client, stream, run, 4, 4)


def test_refill_only_queries_new_candidates(fresh_mysql, monkeypatch):
    run, client = str(uuid.uuid4()), FakeClient()
    queries = []
    unseen = bulk.unseen

    def capture(db, t, source, candidates, *args):
        queries.append([work['id'].split('/')[-1] for work, _ in candidates])
        return unseen(db, t, source, candidates, *args)

    monkeypatch.setattr(bulk, 'unseen', capture)
    stream = [sample(1), sample(1), sample(2), sample(1), sample(3)]
    params = dict(part='snapshot', year=2026, target=3)
    point = bulk.process(iter(stream), params, run, bulk.Archive(client, 'example'), 3, batch_size=3)
    assert queries == [['W1', 'W1', 'W2'], ['W1'], ['W3']]
    assert point['published'] == 3 and point['dedup'] == {'within_batch_source': 2}


def test_second_batch_rollback_and_replay(fresh_mysql, monkeypatch):
    run, client = str(uuid.uuid4()), FakeClient()
    # 同一来源和 DOI 同时重复只记来源，另一条仅规范化 DOI 相同。
    stream = [sample(1), sample(2), sample(1), sample(8).replace(b'abc8', b'ABC2'),
              sample(3), sample(3), sample(4).replace(b'/A7', b'/A9')]
    first = invoke(client, stream, run, 4, 2)
    publish = bulk.publish

    def fail_after_write(db, *args):
        publish(db, *args)
        # 触发真正的主键冲突，连同本批已写入的关联、审计和发件箱一起回滚。
        db.exec_driver_sql('INSERT INTO achievement SELECT * FROM achievement LIMIT 1')

    with monkeypatch.context() as m:
        m.setattr(bulk, 'publish', fail_after_write)
        with pytest.raises(IntegrityError) as error:
            invoke(client, stream, run, 4, 4)
        assert error.value.orig.args[0] == 1062

    affected_tables = ('source_record', 'source_record_revision', 'achievement', 'achievement_source',
              'achievement_revision', 'achievement_scholar', 'contribution_institution',
              'etl_record_result', 'outbox_event', 'audit_log')
    with engine().connect() as db:
        status, point = db.exec_driver_sql('SELECT status,checkpoint FROM ingestion_task').one()
        assert status == 'FAILED' and json.loads(point) == first
        for table in affected_tables:
            assert db.exec_driver_sql('SELECT COUNT(*) FROM ' + table).scalar_one() == 2, table
        assert db.exec_driver_sql('SELECT COUNT(*) FROM scholar').scalar_one() == 1

    objects = client.data.copy()
    done = invoke(client, stream, run, 4, 4)
    assert done['line'] == 7 and done['batches'] == 2
    assert done['dedup'] == {'cross_batch_source': 1, 'cross_batch_doi': 1, 'within_batch_source': 1}
    assert done['excluded'] == {'已有来源或DOI': 3}
    assert invoke(client, [], run, 4, 4) == done
    assert client.data == objects and len(objects) == 2
    with engine().connect() as db:
        for table in affected_tables:
            assert db.exec_driver_sql('SELECT COUNT(*) FROM ' + table).scalar_one() == 4, table
        assert db.exec_driver_sql('SELECT COUNT(*) FROM scholar').scalar_one() == 2
        refs, point = report(db, run, 4)
    stats = verify_objects(bulk.Archive(client, 'example'), refs)
    assert stats['files'] == 2 and stats['records'] == 4 and stats['compressed'] == point['compressed']
    assert sorted(json.loads(line)['snapshot']['line'] for data in objects.values()
                  for line in gzip.decompress(data).splitlines()) == [1, 2, 5, 7]


def test_replay_refuses_inconsistent_audit(fresh_mysql):
    run, client = str(uuid.uuid4()), FakeClient()
    stream = [sample(1), sample(2)]
    with pytest.raises(RuntimeError, match='不足'):
        invoke(client, stream, run)
    with engine().begin() as db:
        db.exec_driver_sql("UPDATE audit_log SET details=JSON_OBJECT('source_record_id','0') LIMIT 1")
    with pytest.raises(ValueError, match='审计'):
        invoke(client, stream + [sample(3)], run)
    assert len(client.data) == 1
    with engine().connect() as db:
        assert db.exec_driver_sql('SELECT status FROM ingestion_task').scalar_one() == 'FAILED'
        assert db.exec_driver_sql('SELECT COUNT(*) FROM achievement').scalar_one() == 2


def test_replay_checks_objects_and_snapshot_before_writing(fresh_mysql):
    client, run = FakeClient(), str(uuid.uuid4())
    stream = [b'bad', sample(1), sample(2), sample(3)]
    with pytest.raises(RuntimeError, match='不足'):
        invoke(client, stream[:-1], run)
    key, packed = client.data.popitem()
    with pytest.raises(ValueError, match='缺失'):
        invoke(client, stream, run)
    client.data[key] = b'broken'
    with pytest.raises(ValueError, match='摘要错误'):
        invoke(client, stream, run)
    client.data[key] = packed
    with pytest.raises(ValueError, match='快照长度不足'):
        invoke(client, stream[:2], run)
    with pytest.raises(ValueError, match='已提交证据'):
        invoke(client, [b'bad', sample(8), *stream[2:]], run)
    with engine().connect() as db:
        assert db.exec_driver_sql('SELECT status FROM ingestion_task').scalar_one() == 'FAILED'
        assert db.exec_driver_sql('SELECT COUNT(*) FROM achievement').scalar_one() == 2
    assert client.data == {key: packed}
    assert invoke(client, stream, run)['line'] == 4


def test_interrupted_run_checks_audit_before_resuming(fresh_mysql, monkeypatch):
    client, run = FakeClient(), str(uuid.uuid4())
    stream = [sample(1), sample(2), sample(3)]
    publish = bulk.publish

    def interrupt(db, t, ctx, batch, uri):
        publish(db, t, ctx, batch, uri)
        if len(batch) == 1:
            raise KeyboardInterrupt()

    with monkeypatch.context() as m:
        m.setattr(bulk, 'publish', interrupt)
        with pytest.raises(KeyboardInterrupt):
            invoke(client, stream, run)
    with engine().begin() as db:
        assert db.exec_driver_sql('SELECT status FROM ingestion_task').scalar_one() == 'RUNNING'
        db.exec_driver_sql('UPDATE audit_log SET actor_id=NULL LIMIT 1')
    with pytest.raises(ValueError, match='审计'):
        invoke(client, stream, run)
    with engine().begin() as db:
        assert db.exec_driver_sql('SELECT COUNT(*) FROM achievement').scalar_one() == 2
        db.exec_driver_sql('UPDATE audit_log SET actor_id=(SELECT requested_by FROM ingestion_task)')
    assert invoke(client, stream, run)['published'] == 3


def test_balanced_but_shifted_checkpoint_cannot_skip_work(fresh_mysql):
    run, client = str(uuid.uuid4()), FakeClient()
    stream = [sample(i) for i in range(1, 5)]
    first = invoke(client, stream, run, until=2)
    with engine().begin() as db:
        db.exec_driver_sql("""UPDATE ingestion_task SET checkpoint=JSON_SET(
            checkpoint,'$.line',3,'$.excluded',JSON_OBJECT('invalid',1))""")
    with pytest.raises(ValueError, match='快照末行'):
        invoke(client, stream, run)
    with engine().begin() as db:
        assert db.exec_driver_sql('SELECT status FROM ingestion_task').scalar_one() == 'PAUSED'
        db.exec_driver_sql('UPDATE ingestion_task SET checkpoint=%s', (json.dumps(first),))
    assert invoke(client, stream, run)['line'] == 3
    with engine().connect() as db:
        rows, point = report(db, run, 3)
    assert [row[3] for row in rows] == [f'https://openalex.org/W{i}' for i in (1, 2, 3)]
    archive = bulk.Archive(client, 'example')
    verify_objects(archive, rows, point=point, part='snapshot')
    with pytest.raises(ValueError, match='快照末行'):
        verify_objects(archive, rows, point=dict(point, line=4), part='snapshot')
    with pytest.raises(ValueError, match='分片'):
        verify_objects(archive, rows, point=point, part='another')
    with pytest.raises(ValueError, match='批次统计'):
        verify_objects(archive, rows, point=dict(point, compressed=1), part='snapshot')


def test_source_change_keeps_original_run_replayable(fresh_mysql, tmp_path, monkeypatch):
    run, client = str(uuid.uuid4()), FakeClient()
    stream = [sample(1), sample(2), sample(3)]
    with pytest.raises(RuntimeError, match='不足'):
        invoke(client, stream[:2], run)
    # 走单条导入的真实变更流程，证据只写入 pytest 临时目录。
    monkeypatch.setattr(collect, 'ROOT', tmp_path / 'backend')
    other, t = str(uuid.uuid4()), tables()
    with engine().begin() as db:
        actor, source = collect.ensure_context(db, t)
        tid = db.execute(t['ingestion_task'].insert().values(
            source_id=source, requested_by=actor, run_id=other, status='RUNNING', parameters={}
        )).inserted_primary_key[0]
        work = bulk.project(json.loads(stream[0]), 'snapshot', 1)
        work['title'] = 'Updated title'
        assert collect.import_record(db, t, work, tid, other, source, actor) == 'review_required'
    assert invoke(client, stream, run)['published'] == 3
    with engine().connect() as db:
        refs, point = report(db, run, 3)
        assert db.exec_driver_sql('SELECT COUNT(*) FROM source_record_revision').scalar_one() == 4
        assert db.exec_driver_sql('SELECT COUNT(*) FROM source_record WHERE task_id=%s', (tid,)).scalar_one() == 1
    verify_objects(bulk.Archive(client, 'example'), refs, point=point, part='snapshot')


@pytest.mark.parametrize('bad', [-1, 0.0, True, '1'])
def test_counters_reject_invalid_values(bad):
    point = dict(total=2, published=1, compressed=1, batches=1, line=2, excluded={'已有来源或DOI': 1})
    with pytest.raises(ValueError, match='去重明细无效'):
        check_counters(dict(point, dedup={'cross_batch_source': bad, 'within_batch_doi': 2}), 2)
    with pytest.raises(ValueError, match='筛选计数无效'):
        check_counters(dict(point, excluded={'invalid': bad}), 2)


def test_report_checks_all_authors_and_source_versions(fresh_mysql):
    client, run = FakeClient(), str(uuid.uuid4())
    work = json.loads(sample(1))
    coauthor = json.loads(sample(2))['authorships'][0]
    coauthor['author'] = dict(id='https://openalex.org/A8', display_name='王宁')
    coauthor['institutions'].append(dict(coauthor['institutions'][0], id='https://openalex.org/I11'))
    work['authorships'].append(coauthor)
    invoke(client, [json.dumps(work).encode(), sample(2), sample(3)], run)
    with engine().connect() as db:
        refs, point = report(db, run, 3)
        assert db.exec_driver_sql('SELECT COUNT(*) FROM achievement_scholar').scalar_one() == 4
        assert db.exec_driver_sql('SELECT COUNT(*) FROM contribution_institution').scalar_one() == 5
    verify_objects(bulk.Archive(client, 'example'), refs, point=point, part='snapshot')
    with engine().connect() as db:
        db.exec_driver_sql("UPDATE achievement_scholar SET raw_name='王凝' WHERE author_order=2")
        with pytest.raises(ValueError, match='作者'):
            report(db, run, 3)
    with engine().connect() as db:
        db.exec_driver_sql("""
            INSERT INTO source_record
                (source_id,task_id,external_id,raw_object_key,content_hash,license_version,rule_version)
            SELECT source_id,task_id,'orphan',raw_object_key,content_hash,license_version,rule_version
              FROM source_record LIMIT 1
        """)
        with pytest.raises(ValueError, match='缺少本批版本'):
            report(db, run, 3)
    with engine().connect() as db:
        db.exec_driver_sql("""
            INSERT INTO source_record_revision
                (source_record_id,task_id,run_id,content_hash,raw_object_key,license_version)
            SELECT source_record_id,task_id,run_id,REPEAT('a',64),raw_object_key,license_version
              FROM source_record_revision LIMIT 1
        """)
        with pytest.raises(ValueError, match='来源版本数量'):
            report(db, run, 3)


def test_legacy_checkpoint_and_reconciliation(fresh_mysql):
    run, client = str(uuid.uuid4()), FakeClient()
    stream = [sample(1), sample(1), sample(2), sample(2), sample(3)]
    invoke(client, stream, run, until=2)
    with engine().begin() as db:
        db.exec_driver_sql("UPDATE ingestion_task SET checkpoint=JSON_REMOVE(checkpoint,'$.dedup')")
        report(db, run, 2)
    done = invoke(client, stream, run)
    assert done['dedup'] == {'legacy': 1, 'cross_batch_source': 1}
    assert done['excluded']['已有来源或DOI'] == 2
    with engine().connect() as db:
        refs, _ = report(db, run, 3)
        db.exec_driver_sql("UPDATE ingestion_task SET checkpoint=JSON_SET(checkpoint,'$.dedup.legacy',2)")
        with pytest.raises(ValueError, match='去重明细'):
            report(db, run, 3)
    with engine().connect() as db:
        db.exec_driver_sql("UPDATE achievement_scholar SET author_order=2 LIMIT 1")
        with pytest.raises(ValueError, match='作者'):
            report(db, run, 3)
    with engine().connect() as db:
        db.exec_driver_sql("UPDATE achievement_revision "
                           "SET snapshot=JSON_SET(snapshot,'$.source_revision_id','0') LIMIT 1")
        with pytest.raises(ValueError, match='发布链路'):
            report(db, run, 3)
    uri, _, digest, source = refs[0]
    with pytest.raises(ValueError, match='行号'):
        verify_objects(bulk.Archive(client, 'example'), [(uri, 0, digest, source), *refs[1:]])


def test_obs_and_transaction_failure(fresh_mysql, monkeypatch):
    client, run = FakeClient(), str(uuid.uuid4())
    stream = [sample(1), sample(2), sample(3)]
    client.corrupt = True
    with pytest.raises(RuntimeError, match='OBS'):
        invoke(client, stream, run)
    client.corrupt = False
    publish = bulk.publish

    def fail(*args):
        publish(*args)
        raise RuntimeError('injected')

    with monkeypatch.context() as m:
        m.setattr(bulk, 'publish', fail)
        with pytest.raises(RuntimeError, match='injected'):
            invoke(client, stream, run)
    with engine().connect() as db:
        assert db.exec_driver_sql('SELECT COUNT(*) FROM achievement').scalar() == 0
        assert db.exec_driver_sql('SELECT COUNT(*) FROM scholar').scalar() == 0
        assert db.exec_driver_sql('SELECT status FROM ingestion_task').scalar() == 'FAILED'
    assert invoke(client, stream, run)['published'] == 3
    assert len(client.data) == 2


def test_replay_after_source_exhaustion(fresh_mysql):
    run, client = str(uuid.uuid4()), FakeClient()
    rows = [sample(i) for i in range(3)]
    with pytest.raises(RuntimeError, match='不足'):
        invoke(client, rows[:2], run)
    assert invoke(client, rows, run)['published'] == 3
    with engine().connect() as db:
        data, _ = report(db, run, 3)
    client.corrupt = True
    with pytest.raises(ValueError, match='摘要错误'):
        verify_objects(bulk.Archive(client, 'example'), data)


def test_snapshot_resume_and_version_guard(tmp_path, monkeypatch):
    import httpx

    part = 'updated_date=2026-10-08/part_0013.gz'
    packed = gzip.compress(sample(1), mtime=0)
    meta = dict(content_length=len(packed))
    manifest = dict(files=[dict(url='s3://openalex/data/jsonl/works/' + part, meta=meta)])
    target = tmp_path / part.replace('/', '_')
    step = len(packed) - 10
    target.with_suffix('.partial').write_bytes(packed[:step])
    target.with_suffix('.etag').write_text('"old"')
    monkeypatch.setattr(fetch_snapshot, 'STEP', step)
    requests = []

    def respond(request):
        if request.method == 'HEAD':
            return httpx.Response(200, headers={'ETag': '"current"', 'Content-Length': str(len(packed))})
        requests.append(request.headers['Range'])
        assert request.headers['If-Match'] == '"current"'
        return httpx.Response(206, content=packed[step:], headers={
            'ETag': '"current"', 'Content-Range': f'bytes {step}-{len(packed)-1}/{len(packed)}'})

    client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    with pytest.raises(ValueError, match='ETag'):
        fetch_snapshot.download(manifest, part, tmp_path, 1)
    target.with_suffix('.etag').write_text('"current"')
    fetch_snapshot.download(manifest, part, tmp_path, 1)
    assert requests == [f'bytes={step}-{len(packed)-1}']
    assert target.read_bytes() == packed


def test_licensed_abstract_and_legacy_replay(fresh_mysql, monkeypatch):
    import verify_cloud
    rows = []
    for i in range(1, 4):
        work = json.loads(sample(i))
        work['primary_location']['license'] = 'cc-by' if i != 3 else 'cc-by-nc'
        work['abstract_inverted_index'] = {'Rain': [0], 'fell': [1]}
        rows.append(json.dumps(work).encode())
    client, run = FakeClient(), str(uuid.uuid4())
    current = bulk.project
    with monkeypatch.context() as m:
        m.setattr(bulk, 'project', lambda *args: current(*args, legacy=True))
        assert invoke(client, rows, run, until=1)['published'] == 1
    assert invoke(client, rows, run)['published'] == 3
    with engine().connect() as conn:
        data = conn.exec_driver_sql('SELECT abstract_text FROM achievement ORDER BY id').scalars().all()
        assert data == [None, 'Rain fell', None]
        refs, _ = report(conn, run, 3)
        assert verify_cloud.verify_objects(bulk.Archive(client, 'example'), refs)['records'] == 3
