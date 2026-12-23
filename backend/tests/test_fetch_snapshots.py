"""本地 HTTP 替身，无需访问 OpenAlex 或 OBS。"""
import gzip
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import uuid

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import fetch_snapshot
import fetch_snapshots as batch
from test_cloud_collect import FakeClient, sample
from cloud_collect import Archive, candidate, engine, process
from verify_cloud import report, verify_objects

PARTS = [f'updated_date=2026-10-08/part_{i:04}.gz' for i in (1, 2)]


@pytest.fixture
def source(tmp_path, monkeypatch):
    data = {p: gzip.compress(sample(i) + b'\n', mtime=0) for i, p in enumerate(PARTS, 1)}
    entries = [dict(url=batch.PREFIX + p, meta=dict(content_length=len(b))) for p, b in data.items()]
    (tmp_path / 'manifest.json').write_text(json.dumps(dict(files=entries)))
    calls, faults = [], {}

    def respond(request):
        part = str(request.url).removeprefix(fetch_snapshot.BASE)
        body = data[part]
        headers = {'ETag': '"v1"', 'Content-Length': str(len(body))}
        if request.method == 'HEAD':
            return httpx.Response(200, headers=headers)
        assert request.headers['If-Match'] == '"v1"'
        start, end = map(int, request.headers['Range'][6:].split('-'))
        calls.append((part, start, end))
        headers = {'ETag': '"v1"', 'Content-Range': f'bytes {start}-{end}/{len(body)}'}
        if part in faults:
            return faults[part](request, headers)
        return httpx.Response(206, headers=headers, content=body[start:end + 1])

    client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(fetch_snapshot, 'time', SimpleNamespace(sleep=lambda _: None, monotonic=lambda: 10))
    monkeypatch.setattr(fetch_snapshot, 'STEP', 64)
    return data, calls, faults


def test_disconnect_both_then_handoff(tmp_path, source, monkeypatch, capsys):
    data, calls, faults = source

    def disconnect(request, headers):
        if calls[-1][1]:
            raise httpx.ReadError('模拟断网')
        return httpx.Response(206, headers=headers, content=data[calls[-1][0]][:64])

    faults.update(dict.fromkeys(PARTS, disconnect))
    first = batch.run(tmp_path, PARTS, 4096)
    assert len(first['failures']) == 2 and first['retries'] == 10
    assert first['downloaded_bytes'] == 128 and not first['files']
    faults.clear()
    calls.clear()
    monkeypatch.setattr(sys, 'argv', ['fetch_snapshots', '--directory', str(tmp_path),
                                    '--max-bytes', '4096', *PARTS, PARTS[0]])
    assert batch.main() == 0
    result = json.loads((tmp_path / 'snapshot-report.json').read_bytes())
    assert result == json.loads(capsys.readouterr().out)
    assert result['downloaded_bytes'] == sum(map(len, data.values())) - 128
    assert len(result['files']) == 2 and not result['failures']
    for item in result['files']:
        part = item['part']
        assert min(a for p, a, b in calls if p == part) == 64
        path = tmp_path / item['file']
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item['sha256']
        with gzip.open(path) as stream:
            record, reason = candidate(next(stream), part, 1, 2026)
        assert record and reason is None
    calls.clear()
    assert batch.run(tmp_path, PARTS, 1)['downloaded_bytes'] == 0
    assert not calls


def test_budget_across_parts(tmp_path, source):
    data, calls, _ = source
    assert batch.run(tmp_path, PARTS, 0)['pending'] == PARTS and not calls
    limit = len(data[PARTS[0]]) + 13
    result = batch.run(tmp_path, PARTS, limit)
    assert result['downloaded_bytes'] == limit and result['pending'] == PARTS[1:]
    assert calls[-1] == (PARTS[1], 0, 12)
    calls.clear()
    done = batch.run(tmp_path, PARTS, len(data[PARTS[1]]) - 13)
    assert calls[0][1] == 13 and len(done['files']) == 2 and not done['pending']


def test_retry_counts_partial_response(tmp_path, source):
    data, calls, faults = source

    def broken():
        yield b'1234'
        raise httpx.ReadError('流中断')

    def fail_once(request, headers):
        faults.clear()
        return httpx.Response(206, headers=headers, content=broken())

    faults[PARTS[0]] = fail_once
    result = batch.run(tmp_path, PARTS, 17)
    assert result['downloaded_bytes'] == 17 and result['retries'] == 1
    assert result['pending'] == PARTS and calls[-1] == (PARTS[0], 0, 12)
    assert next(tmp_path.glob('*.partial')).read_bytes() == data[PARTS[0]][:13]


@pytest.mark.parametrize('declared,received', [(None, 20), ('20', 0)])
def test_overlong_response_stops_before_publish(tmp_path, source, declared, received):
    data, calls, faults = source
    part = PARTS[0]

    def oversized(request, headers):
        if declared:
            headers['Content-Length'] = declared

        def stream():
            if declared:
                pytest.fail('已知响应长度不符时不应读取正文')
            yield data[part][:20]
            pytest.fail('超长后不应继续读流')

        return httpx.Response(206, headers=headers, content=stream())

    faults[part] = oversized
    result = batch.run(tmp_path, PARTS if not declared else [part], 13)
    assert calls == [(part, 0, 12)] and not result['files']
    assert result['failures'][0]['downloaded_bytes'] == result['downloaded_bytes'] == received
    assert result['overrun_bytes'] == max(0, received - 13)
    assert result['pending'] == (PARTS[1:] if not declared else [])
    assert not list(tmp_path.glob('*.gz')) and not next(tmp_path.glob('*.partial')).read_bytes()
    faults.clear()
    done = batch.run(tmp_path, PARTS, 4096)
    assert len(done['files']) == 2 and done['overrun_bytes'] == 0


def test_corrupt_cache_isolated_then_repaired(tmp_path, source):
    data, calls, _ = source
    part = PARTS[0]
    path = tmp_path / part.replace('/', '_')
    damaged = bytearray(data[part])
    damaged[-8] ^= 1
    path.with_suffix('.partial').write_bytes(damaged)
    path.with_suffix('.etag').write_text('"v1"')
    result = batch.run(tmp_path, PARTS, 4096)
    assert result['failures'][0]['part'] == part and not path.exists()
    assert next(tmp_path.glob('*.corrupt')).read_bytes() == damaged
    assert result['files'][0]['part'] == PARTS[1]
    assert len(batch.run(tmp_path, PARTS, 4096)['files']) == 2
    assert path.read_bytes() == data[part]


def test_changed_version_and_missing_entry(tmp_path, source):
    _, calls, _ = source
    batch.run(tmp_path, PARTS, 11)
    next(tmp_path.glob('*.etag')).write_text('"old"')
    calls.clear()
    result = batch.run(tmp_path, [PARTS[0], '../unknown'], 100)
    assert len(result['failures']) == 2 and 'ETag' in result['failures'][0]['error']
    assert not calls and not result['files']


@pytest.mark.parametrize('status', [200, 412])
def test_rejected_range(tmp_path, source, status):
    _, calls, faults = source
    faults[PARTS[0]] = lambda req, headers: httpx.Response(status)
    result = batch.run(tmp_path, PARTS[:1], 4096)
    assert len(calls) == 1 and result['failures'] and not result['files']
    assert not list(tmp_path.glob('*.gz'))


def test_mysql_handoff(tmp_path, source, fresh_mysql):
    archive = Archive(FakeClient(), 'example')
    result = batch.run(tmp_path, PARTS, 4096)
    assert len(result['files']) == 2
    for item in result['files']:
        run = str(uuid.uuid4())
        params = dict(part=item['part'], sha256=item['sha256'], year=2026, target=1)
        with gzip.open(tmp_path / item['file']) as stream:
            state = process(stream, params, run, archive, 1)
        assert state['published'] == 1
        with engine().connect() as db:
            rows, _ = report(db, run, 1)
            assert verify_objects(archive, rows)['records'] == 1
    with engine().connect() as db:
        assert db.exec_driver_sql('SELECT COUNT(*) FROM achievement').scalar() == 2
