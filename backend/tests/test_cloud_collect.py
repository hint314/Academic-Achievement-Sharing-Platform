"""独立 MySQL 库验证云端采集，OBS 只使用内存替身。"""
import gzip
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import uuid

import pytest

from app.db import engine

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import cloud_collect as bulk
import fetch_snapshot
from verify_cloud import report, verify_objects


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
    with pytest.raises(RuntimeError, match='不能更换'):
        invoke(client, stream, run, 4, 4)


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
