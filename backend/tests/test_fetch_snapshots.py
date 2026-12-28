"""本地 HTTP 替身，无需访问 OpenAlex 或 OBS。"""
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
from threading import Thread
import time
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


def prepare_parts(tmp_path):
    data = {p: gzip.compress(sample(i) + b'\n', mtime=0) for i, p in enumerate(PARTS, 1)}
    entries = [dict(url=batch.PREFIX + p, meta=dict(content_length=len(b))) for p, b in data.items()]
    (tmp_path / 'manifest.json').write_text(json.dumps(dict(files=entries)))
    return data


@pytest.fixture
def source(tmp_path, monkeypatch):
    data = prepare_parts(tmp_path)
    calls, faults = [], {}

    def respond(request):
        part = str(request.url).removeprefix(fetch_snapshot.BASE)
        body = data[part]
        headers = {'ETag': '"v1"', 'Content-Length': str(len(body))}
        if request.method == 'HEAD':
            if 'HEAD' in faults:
                return faults['HEAD'](request, headers)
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


@pytest.mark.parametrize('status', [200, 401, 412, 416])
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


def test_local_http_resume(tmp_path, monkeypatch, capsys):
    """真实回环 HTTP，第二段只交付 4 字节即断开，两个分片都需跨运行续传。"""
    data = prepare_parts(tmp_path)
    interrupted = True
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.send_response(200)
            self.send_header('ETag', '"v1"')
            self.send_header('Content-Length', str(len(data[self.path[1:]])))
            self.end_headers()

        def do_GET(self):
            part = self.path[1:]
            body = data[part]
            start, end = map(int, self.headers['Range'][6:].split('-'))
            requests.append((part, start, end, self.headers['If-Match']))
            self.send_response(206)
            self.send_header('ETag', '"v1"')
            self.send_header('Content-Range', f'bytes {start}-{end}/{len(body)}')
            self.send_header('Content-Length', str(end - start + 1))
            self.end_headers()
            self.wfile.write(body[start:start + 4])
            self.wfile.flush()
            time.sleep(0.01)
            if interrupted and start == 64:
                self.close_connection = True
                return
            self.wfile.write(body[start + 4:end + 1])

    monkeypatch.setenv('NO_PROXY', '127.0.0.1')
    monkeypatch.setattr(fetch_snapshot, 'STEP', 64)
    monkeypatch.setattr(fetch_snapshot, 'time', SimpleNamespace(sleep=lambda _: None, monotonic=time.monotonic))
    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        monkeypatch.setattr(fetch_snapshot, 'BASE', f'http://127.0.0.1:{server.server_port}/')
        worker = Thread(target=server.serve_forever, args=(0.02,))
        worker.start()
        try:
            first = batch.run(tmp_path, PARTS, 4096)
            assert len(first['failures']) == 2 and not first['files']
            assert first['retries'] == 10 and first['downloaded_bytes'] == 2 * (64 + 6 * 4)
            total = sum(map(len, data.values()))
            log = capsys.readouterr().err
            assert f'已保存 128 B | 预计剩余 {total - 128} B | 重试 10' in log
            for part in PARTS:
                path = tmp_path / part.replace('/', '_')
                assert path.with_suffix('.partial').read_bytes() == data[part][:64]
                assert not path.exists()
                assert requests.count((part, 64, 127, '"v1"')) == 6
            interrupted = False
            requests.clear()
            done = batch.run(tmp_path, PARTS, total - 128)
            resumed = capsys.readouterr().err
            assert '本次实收 0 B | 已保存 128 B' in resumed
            assert '预计剩余 0 B | 重试 0' in resumed
            assert done['downloaded_bytes'] == total - 128 and not done['failures']
            assert [f['part'] for f in done['files']] == PARTS
            for i, item in enumerate(done['files'], 1):
                part = item['part']
                assert f'[{i}/2] {part} 续传 偏移 64 B' in resumed
                assert next(r for r in requests if r[0] == part) == (part, 64, 127, '"v1"')
                assert (tmp_path / item['file']).read_bytes() == data[part]
                assert item['sha256'] == hashlib.sha256(data[part]).hexdigest()
            print(log, resumed, json.dumps(done, ensure_ascii=False), sep='\n')
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize('header,value', [('ETag', '"v2"'), ('Content-Range', 'bytes 0-63/999')])
def test_wrong_segment_after_checkpoint(tmp_path, source, header, value):
    data, calls, faults = source
    part = PARTS[0]
    batch.run(tmp_path, [part], 64)

    def wrong(request, headers):
        headers[header] = value
        return httpx.Response(206, headers=headers, content=data[part][64:128])

    faults[part] = wrong
    result = batch.run(tmp_path, [part], 4096)
    assert header in result['failures'][0]['error']
    assert not result['files'] and calls[-1] == (part, 64, 127)
    assert next(tmp_path.glob('*.partial')).read_bytes() == data[part][:64]
    assert not list(tmp_path.glob('*.gz'))


def test_damaged_gzip_from_http(tmp_path, source, capsys):
    data, _, _ = source
    part = PARTS[0]
    damaged = bytearray(data[part])
    damaged[-8] ^= 1
    data[part] = bytes(damaged)
    result = batch.run(tmp_path, [part], 4096)
    assert 'gzip' in result['failures'][0]['error']
    assert not result['files'] and not list(tmp_path.glob('*.gz'))
    assert next(tmp_path.glob('*.corrupt')).read_bytes() == damaged
    assert f'已保存 0 B | 预计剩余 {len(damaged)} B' in capsys.readouterr().err


def test_slow_progress_distinguishes_inflight_from_saved(tmp_path, source, monkeypatch, capsys):
    data, _, faults = source
    part = PARTS[0]
    now = 0
    monkeypatch.setattr(batch, 'time', SimpleNamespace(monotonic=lambda: now))

    def slow():
        nonlocal now
        now += 2
        yield data[part][:4]
        yield data[part][4:16]

    faults[part] = lambda req, headers: httpx.Response(206, headers=headers, content=slow())
    result = batch.run(tmp_path, [part, part], 16)
    assert result['pending'] == [part] and result['downloaded_bytes'] == 16
    log = capsys.readouterr().err
    assert log.count('接收') == 1
    assert f'本次实收 4 B | 已保存 0 B | 预计剩余 {len(data[part])} B' in log
    assert f'预算用尽 偏移 16 B | 本次实收 16 B | 已保存 16 B | 预计剩余 {len(data[part]) - 16} B' in log


@pytest.mark.parametrize('partial', [False, True])
def test_bad_size_preserved_and_recoverable(tmp_path, source, partial):
    data, calls, _ = source
    part = PARTS[0]
    target = tmp_path / part.replace('/', '_')
    bad = data[part] + b'excess' if partial else data[part][:50]
    path = target.with_suffix('.partial') if partial else target
    path.write_bytes(bad)
    target.with_suffix('.etag').write_text('"v1"')
    result = batch.run(tmp_path, [part], 4096)
    assert not calls and not result['files'] and '隔离' in result['failures'][0]['error']
    assert next(tmp_path.glob('*.corrupt')).read_bytes() == bad
    assert not path.exists()
    assert batch.run(tmp_path, [part], 4096)['files'][0]['size'] == len(data[part])
    assert target.read_bytes() == data[part]


def test_head_timeout_then_rate_limit(tmp_path, source, monkeypatch):
    data, calls, faults = source
    delays = []
    monkeypatch.setattr(fetch_snapshot.time, 'sleep', delays.append)

    def timeout(request, headers):
        faults.pop('HEAD')
        raise httpx.ConnectTimeout('模拟超时')

    def limited(request, headers):
        faults.clear()
        return httpx.Response(429, headers={'Retry-After': '15'})

    part = PARTS[0]
    faults.update({'HEAD': timeout, part: limited})
    result = batch.run(tmp_path, [part], len(data[part]))
    assert result['retries'] == result['files'][0]['retries'] == 2
    assert 15 in delays and calls[0] == calls[1]
    assert result['downloaded_bytes'] == len(data[part])


def test_one_pass_digest_includes_all_members_and_padding(tmp_path, monkeypatch):
    raw = gzip.compress(b'first') + gzip.compress(b'second') + bytes(17)
    path = tmp_path / 'members.gz'
    path.write_bytes(raw)
    read = fetch_snapshot.DigestReader.read
    received = 0

    def count(reader, size=-1):
        nonlocal received
        chunk = read(reader, size)
        received += len(chunk)
        return chunk

    monkeypatch.setattr(fetch_snapshot.DigestReader, 'read', count)
    assert fetch_snapshot.verify_gzip(path, len(raw)) == hashlib.sha256(raw).hexdigest()
    assert received == len(raw)
