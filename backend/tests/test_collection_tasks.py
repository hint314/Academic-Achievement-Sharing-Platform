"""默认应用采集任务和故障演练。每个场景独立保存来源限频记录，只使用本地固定样本。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app import collect, db
from app import collection_executor as worker
from app.main import app
from factories import WEB, create_account, csrf, login, name

PATH = '/api/admin/collection-tasks'
SOURCES = '/api/admin/collection-sources'
REAL_FETCH = {'openalex': collect.fetch_openalex, 'dblp': collect.fetch_dblp}


@pytest.fixture
def admin(fresh_mysql, monkeypatch, tmp_path):
    with db.engine().begin() as conn:
        collect.ensure_context(conn, db.tables())
    monkeypatch.setattr(collect, 'ROOT', tmp_path / 'backend')
    # 模拟数据从写入时就带上标记，避免与真实成果混淆。
    original = collect.import_record

    def synthetic(conn, t, work, *args):
        assert conn.engine.url.database.startswith('aasp_test_') and work['synthetic']
        return original(conn, t, work, *args, synthetic=True)

    monkeypatch.setattr(collect, 'import_record', synthetic)

    def offline(*args):
        pytest.fail('测试不允许访问外部来源')

    monkeypatch.setattr(collect, 'fetch_openalex', offline)
    monkeypatch.setattr(collect, 'fetch_dblp', offline)
    with TestClient(app, headers=WEB, client=(name(), 50000)) as client:
        client.headers.update(csrf(login(client, create_account(role='ADMIN'))))
        yield client


@pytest.fixture
def payload(admin):
    options = admin.get(SOURCES).json()['items']
    source = next(s for s in options if s['name'] == 'OpenAlex')
    return dict(source_id=source['source_id'], request_key=uuid4().hex,
                parameters={'query': ' software engineering ', 'limit': 10})


def create(admin, payload):
    response = admin.post(PATH, json=payload)
    assert response.status_code == 202, response.text
    return response.json()


def detail(admin, task):
    return admin.get(PATH + '/' + task['task_id']).json()


def control(admin, task, action, key=None, expected=200):
    response = admin.post(f"{PATH}/{task['task_id']}/{action}", json={
        'expected_version': task['version'], 'command_key': key or uuid4().hex})
    assert response.status_code == expected, response.text
    return response.json()


def sample(i):
    return {'id': f'https://openalex.org/W90000000{i}', 'title': f'固定样本 {i}',
            'synthetic': True, 'type': 'article', 'publication_year': 2025,
            'primary_topic': {'id': 'https://openalex.org/T900', 'display_name': '模拟领域'}}


def dblp_payload(payload):
    with db.engine().begin() as conn:
        _, source = collect.ensure_context(conn, db.tables(), 'dblp')
    return dict(payload, source_id=str(source), request_key=uuid4().hex)


@pytest.fixture
def schedule_clock(monkeypatch):
    now = [datetime(2026, 12, 24, 9, 59)]
    monkeypatch.setattr(collect, 'now', lambda: now[0])
    monkeypatch.setenv('AASP_SCHEDULER_ENABLED', '1')

    def advance(seconds):
        now[0] += timedelta(seconds=seconds)

    return advance


def test_schedule_due_window_restart_and_manual(admin, payload, monkeypatch, schedule_clock):
    first = create(admin, payload)
    second = create(admin, dblp_payload(payload))
    task = db.tables()['ingestion_task']
    with db.engine().begin() as conn:
        conn.execute(update(task).where(task.c.id.in_([int(first['task_id']), int(second['task_id'])]))
                     .values(scheduled_at=collect.now() + timedelta(minutes=1)))
    requests = []

    def fetch(key, *_):
        requests.append(key)
        return [], True

    monkeypatch.setattr(worker, 'fetch_page', fetch)
    assert not worker.schedule_once() and requests == []
    schedule_clock(60)
    assert worker.schedule_once()
    assert not worker.schedule_once()
    db.engine().dispose()
    schedule_clock(59)
    assert not worker.schedule_once()
    assert detail(admin, first)['status'] == 'SUCCEEDED'
    assert detail(admin, second) == second and requests == ['openalex']
    assert worker.run_once() and requests == ['openalex', 'dblp']


def test_schedule_concurrent_and_disabled(admin, payload, monkeypatch, schedule_clock):
    create(admin, payload)
    create(admin, dblp_payload(payload))
    requests = []

    def fetch(key, *_):
        requests.append(key)
        return [], True

    monkeypatch.setattr(worker, 'fetch_page', fetch)
    with monkeypatch.context() as m:
        m.delenv('AASP_SCHEDULER_ENABLED')
        assert not worker.schedule_once() and not requests
    gate = Barrier(2)

    def trigger(_):
        gate.wait(timeout=10)
        return worker.schedule_once()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(trigger, range(2))) == [False, True]
    assert len(requests) == 1
    schedule_clock(60)
    monkeypatch.setenv('AASP_SCHEDULER_ENABLED', '0')
    assert not worker.schedule_once() and len(requests) == 1
    monkeypatch.setenv('AASP_SCHEDULER_ENABLED', '1')
    assert worker.schedule_once() and requests == ['openalex', 'dblp']


def test_schedule_pause_resume_and_expired_lease(admin, payload, monkeypatch, schedule_clock):
    job = create(admin, payload)
    offsets = []

    def fetch(key, params, offset):
        offsets.append(offset)
        return [sample(offset + 1)], offset == 1

    monkeypatch.setattr(worker, 'fetch_page', fetch)
    assert worker.schedule_once()
    first = detail(admin, job)
    assert first['status'] == 'RUNNING' and first['processed'] == 1
    paused = control(admin, first, 'pauses')
    schedule_clock(60)
    assert not worker.schedule_once() and offsets == [0]
    control(admin, paused, 'resumptions')
    # 只完成认领即中断，租约到期后由新的调度进程继续。
    old = worker.claim(window=collect.now().isoformat(timespec='minutes'))
    assert old
    db.engine().dispose()
    schedule_clock(60)
    assert not worker.schedule_once() and offsets == [0]
    schedule_clock(30)
    assert worker.schedule_once() and not worker.step(*old)
    done = detail(admin, job)
    assert (done['run_id'], done['status'], done['processed']) == (job['run_id'], 'SUCCEEDED', 2)
    assert offsets == [0, 1]


def test_schedule_pause_during_fetch_rejects_late_page(admin, payload, monkeypatch, schedule_clock):
    job = create(admin, payload)
    offsets = []

    def fetch(key, params, offset):
        offsets.append(offset)
        if len(offsets) == 1:
            control(admin, detail(admin, job), 'pauses')
        return [sample(1)], True

    monkeypatch.setattr(worker, 'fetch_page', fetch)
    assert worker.schedule_once()
    paused = detail(admin, job)
    assert paused['status'] == 'PAUSED' and paused['processed'] == 0
    schedule_clock(60)
    assert not worker.schedule_once() and offsets == [0]
    control(admin, paused, 'resumptions')
    assert worker.schedule_once() and offsets == [0, 0]
    assert detail(admin, job)['processed'] == 1


@pytest.mark.parametrize('action,status', [('pauses', 'PAUSED'), ('stops', 'STOPPED')])
def test_schedule_control_after_reservation(admin, payload, monkeypatch, schedule_clock, action, status):
    job = create(admin, payload)
    owned = worker.owned
    checks = []

    def intervene(conn, task_id, owner):
        checks.append(task_id)
        if len(checks) == 2:
            # 第一次事务已提交，模拟管理员抢在本轮派发前操作。
            with db.engine().connect() as other:
                assert worker.service.find(other, task_id).checkpoint['request_after']
            control(admin, detail(admin, job), action)
        return owned(conn, task_id, owner)

    monkeypatch.setattr(worker, 'owned', intervene)
    monkeypatch.setattr(worker, 'fetch_page', lambda *_: pytest.fail('控制操作生效后仍发起请求'))
    assert worker.schedule_once()
    current = detail(admin, job)
    assert current['status'] == status and current['processed'] == 0
    schedule_clock(60)
    assert not worker.schedule_once()


@pytest.mark.parametrize('source', ['openalex', 'dblp'])
def test_schedule_rate_limit_no_busy_retry(admin, payload, monkeypatch, schedule_clock, source):
    if source == 'dblp':
        payload = dblp_payload(payload)
    first = create(admin, payload)
    second = create(admin, dict(payload, request_key=uuid4().hex))
    calls = []

    def fetch(request):
        calls.append(collect.now())
        if len(calls) == 1:
            return httpx.Response(429, headers={'Retry-After': '120'})
        return httpx.Response(200, json={'results': [], 'result': {'hits': {'hit': []}}})

    client = httpx.Client
    monkeypatch.setattr(collect, 'network_proxy', lambda: None)
    monkeypatch.setattr(httpx, 'Client', lambda **kw: client(transport=httpx.MockTransport(fetch)))
    monkeypatch.setattr(collect, 'fetch_' + source, REAL_FETCH[source])
    assert worker.schedule_once()
    failed = detail(admin, first)
    assert (failed['status'], failed['error_code']) == ('FAILED', 'RATE_LIMITED')
    db.engine().dispose()
    for delta in (0, 60, 59):
        schedule_clock(delta)
        assert not worker.schedule_once() and len(calls) == 1
    schedule_clock(1)
    assert worker.schedule_once() and len(calls) == 2
    assert detail(admin, second)['status'] == 'SUCCEEDED' and detail(admin, first) == failed


def test_source_queue_survives_restart_and_skips_throttled_head(admin, payload, monkeypatch):
    clock = collect.now()
    monkeypatch.setattr(collect, 'now', lambda: clock)
    source = db.tables()['data_source']
    with db.engine().begin() as conn:
        conn.execute(update(source).where(source.c.id == int(payload['source_id'])).values(
            access_policy=func.json_set(source.c.access_policy, '$.request_interval_seconds', 7)))
    requests = []

    def empty_page(key, params, offset):
        requests.append((key, params['query'], offset))
        return [], True

    monkeypatch.setattr(worker, 'fetch_page', empty_page)
    first = create(admin, payload)
    second = create(admin, dict(payload, request_key=uuid4().hex,
                                parameters={'query': 'second', 'limit': 25}))
    third = create(admin, dblp_payload(payload))
    assert worker.run_once()
    assert detail(admin, first)['total'] == 0
    # 丢弃连接后重新领取，不依赖执行器进程内的计时器。
    db.engine().dispose()
    assert worker.run_once()
    assert detail(admin, third)['status'] == 'SUCCEEDED'
    clock += timedelta(seconds=7, microseconds=-1)
    assert not worker.run_once()
    assert detail(admin, second) == second
    clock += timedelta(microseconds=1)
    assert worker.run_once()
    assert detail(admin, second)['status'] == 'SUCCEEDED'
    assert requests == [('openalex', 'software engineering', 0),
                        ('dblp', 'software engineering', 0), ('openalex', 'second', 0)]


def test_future_task_yields_to_ready_job_and_obeys_default_interval(admin, payload, monkeypatch):
    clock = collect.now()
    monkeypatch.setattr(collect, 'now', lambda: clock)
    monkeypatch.setattr(collect, 'fetch_openalex', lambda *_: [])
    scheduled = create(admin, payload)
    task, source = db.tables()['ingestion_task'], db.tables()['data_source']
    with db.engine().begin() as conn:
        conn.execute(update(task).where(task.c.id == int(scheduled['task_id'])).values(
            scheduled_at=clock + timedelta(seconds=5)))
        # 旧来源可能没有间隔配置。
        conn.execute(update(source).where(source.c.id == int(payload['source_id'])).values(
            access_policy=func.json_remove(source.c.access_policy, '$.request_interval_seconds')))
    assert not worker.claim()
    clock += timedelta(seconds=4)
    ready = create(admin, dict(payload, request_key=uuid4().hex))
    assert worker.run_once() and detail(admin, ready)['status'] == 'SUCCEEDED'
    clock += timedelta(seconds=1)
    assert not worker.claim() and detail(admin, scheduled) == scheduled
    clock += timedelta(seconds=1)
    assert worker.run_once() and detail(admin, scheduled)['status'] == 'SUCCEEDED'


def test_concurrent_workers_serialize_one_source(admin, payload, monkeypatch):
    clock = collect.now()
    monkeypatch.setattr(collect, 'now', lambda: clock)
    first = create(admin, payload)
    second = create(admin, dict(payload, request_key=uuid4().hex))
    third = create(admin, dblp_payload(payload))
    start = Barrier(2, timeout=10)

    def claim_one():
        start.wait()
        return worker.claim()

    with ThreadPoolExecutor(max_workers=2) as pool:
        leases = [pool.submit(claim_one) for _ in range(2)]
        claimed = [future.result() for future in leases]
    assert {lease[0] for lease in claimed if lease} == {int(first['task_id']), int(third['task_id'])}
    clock += worker.LEASE - timedelta(microseconds=1)
    assert not worker.claim()
    assert detail(admin, second) == second
    clock += timedelta(microseconds=1)
    replacement = worker.claim()
    assert replacement[0] == int(first['task_id'])
    old = next(lease for lease in claimed if lease[0] == replacement[0])
    assert not worker.step(*old)
    assert detail(admin, first)['run_id'] == first['run_id']


def test_paging_yields_to_other_source_and_stop_cancels_wait(admin, payload, monkeypatch):
    clock = collect.now()
    monkeypatch.setattr(collect, 'now', lambda: clock)
    calls = []

    def pages(key, params, offset):
        calls.append((key, offset))
        if key == 'dblp':
            return [], True
        return [sample(90 + offset)], offset == 1

    monkeypatch.setattr(worker, 'fetch_page', pages)
    task = create(admin, payload)
    other = create(admin, dblp_payload(payload))
    assert worker.run_once()
    waiting = detail(admin, task)
    assert waiting['status'] == 'RUNNING' and waiting['processed'] == 1 and waiting['total'] is None
    assert worker.run_once() and detail(admin, other)['status'] == 'SUCCEEDED'
    paused = control(admin, waiting, 'pauses')
    resumed = control(admin, paused, 'resumptions')
    assert not worker.run_once()
    stopped = control(admin, resumed, 'stops')
    clock += worker.LEASE
    assert not worker.run_once()
    assert detail(admin, task) == stopped
    assert calls == [('openalex', 0), ('dblp', 0)]


def test_timeout_does_not_block_other_sources(admin, payload, monkeypatch):
    clock = collect.now()
    monkeypatch.setattr(collect, 'now', lambda: clock)
    calls = []

    def pages(key, params, offset):
        calls.append(key)
        if len(calls) == 1:
            raise httpx.ReadTimeout('模拟来源超时')
        return [], True

    monkeypatch.setattr(worker, 'fetch_page', pages)
    first = create(admin, payload)
    second = create(admin, dict(payload, request_key=uuid4().hex))
    other = create(admin, dblp_payload(payload))
    assert worker.run_once()
    assert detail(admin, first)['status'] == 'RETRYING'
    assert worker.run_once() and detail(admin, other)['status'] == 'SUCCEEDED'
    clock += timedelta(seconds=59)
    assert not worker.claim()
    assert detail(admin, second) == second
    clock += timedelta(seconds=1)
    assert worker.run_once() and detail(admin, first)['status'] == 'SUCCEEDED'
    assert not worker.claim()
    clock += timedelta(seconds=2)
    assert worker.run_once() and detail(admin, second)['status'] == 'SUCCEEDED'
    assert calls == ['openalex', 'dblp', 'openalex', 'openalex']


@pytest.mark.parametrize('header,wait', [('120', 120), ('date', 120), ('0', 2), (None, 60)])
def test_rate_limit_delays_queued_requests_without_retrying_failed_task(
        admin, payload, monkeypatch, header, wait):
    clock = collect.now().replace(microsecond=0)
    monkeypatch.setattr(collect, 'now', lambda: clock)
    if header == 'date':
        header = format_datetime((clock + timedelta(seconds=wait)).replace(tzinfo=timezone.utc), usegmt=True)

    def limited(*args):
        if header is None:
            raise RuntimeError('OpenAlex rate limit reached. Respect Retry-After and retry later.')
        httpx.Response(429, headers={'Retry-After': header},
                       request=httpx.Request('GET', 'https://example.invalid/')).raise_for_status()

    monkeypatch.setattr(collect, 'fetch_openalex', limited)
    monkeypatch.setattr(collect, 'fetch_dblp', lambda *_: [])
    first = create(admin, payload)
    next_task = create(admin, dict(payload, request_key=uuid4().hex))
    other = create(admin, dblp_payload(payload))
    assert worker.run_once()
    failed = detail(admin, first)
    assert (failed['status'], failed['error_code']) == ('FAILED', 'RATE_LIMITED')
    assert worker.run_once() and detail(admin, other)['status'] == 'SUCCEEDED'
    clock += timedelta(seconds=wait, microseconds=-1)
    assert not worker.claim()
    clock += timedelta(microseconds=1)
    monkeypatch.setattr(collect, 'fetch_openalex', lambda *_: [])
    assert worker.run_once() and detail(admin, next_task)['status'] == 'SUCCEEDED'
    assert detail(admin, first) == failed


def test_late_response_cannot_replace_new_lease_page(admin, payload, monkeypatch):
    clock = collect.now()
    monkeypatch.setattr(collect, 'now', lambda: clock)
    monkeypatch.setattr(worker, 'LEASE', timedelta(seconds=1))
    task = create(admin, payload)
    old = worker.claim()
    replacement = None

    def slow_fetch(*args):
        nonlocal clock, replacement
        # 请求还没返回就失去租约，接管者仍要等满来源间隔。
        clock += timedelta(seconds=1)
        assert not worker.claim()
        clock += timedelta(seconds=1)
        replacement = worker.claim()
        assert replacement[0] == old[0] and replacement[1] != old[1]
        monkeypatch.setattr(collect, 'fetch_openalex', lambda *_: [sample(95)])
        assert worker.step(*replacement)
        return [sample(96)]

    monkeypatch.setattr(collect, 'fetch_openalex', slow_fetch)
    assert not worker.step(*old)
    assert not worker.step(*replacement)
    final = detail(admin, task)
    assert final['status'] == 'SUCCEEDED' and final['run_id'] == task['run_id']
    assert final['processed'] == final['progress']['published'] == 1
    raw = db.tables()['source_record']
    with db.engine().connect() as conn:
        assert conn.scalars(select(raw.c.external_id).where(raw.c.task_id == old[0])).all() == [sample(95)['id']]


def test_collection_schema_on_default_app():
    paths = app.openapi()['paths']
    assert 'get' in paths[SOURCES] and 'get' in paths[PATH]
    detail_path = PATH + '/{task_id}'
    assert 'get' in paths[detail_path]
    for action in ('pauses', 'resumptions', 'stops', 'retries'):
        assert 'post' in paths[f'{detail_path}/{action}']
    assert set(paths[PATH]['post']['responses']) == {'202', '401', '403', '409', '422'}
    operations = [op for url, methods in paths.items() if url.startswith('/api/admin/collection-')
                  for op in methods.values()]
    assert len(operations) == 8
    assert all(op['x-access'] == '管理员' for op in operations)


def test_access(admin, payload):
    with TestClient(app, headers=WEB, client=(name(), 50000)) as client:
        assert client.get(SOURCES).status_code == client.get(PATH).status_code == 401
        assert client.post(PATH, json=payload).status_code == 401
        user = login(client, create_account())
        assert client.get(PATH).status_code == 403
        assert client.post(PATH, json=payload, headers=csrf(user)).status_code == 403
        assert client.post(PATH + '/1/stops', json={}, headers=csrf(user)).status_code == 403
    for headers in [{'X-CSRF-Token': 'invalid'}, {'X-AASP-Client': ''}, {'Sec-Fetch-Site': 'cross-site'}]:
        assert admin.post(PATH, json=payload, headers=headers).status_code == 403


def test_creation_replay_and_conflicts(admin, payload):
    task = create(admin, payload)
    assert task == create(admin, payload)
    assert task['status'] == 'PENDING' and task['processed'] == 0
    assert task['error_code'] is None and task['total'] is None
    assert task['version'] == '1' and task['task_id'].isdigit()
    assert admin.get(PATH).json()['items'].count(task) == 1
    assert admin.get(PATH + '/99999999').status_code == 404
    assert admin.get(PATH + '/-1').status_code == 422
    payload['parameters']['limit'] = 1
    assert admin.post(PATH, json=payload).status_code == 409
    control(admin, task, 'pauses', expected=409)
    key = uuid4().hex
    stopped = control(admin, task, 'stops', key)
    assert stopped['status'] == 'STOPPED'
    assert control(admin, task, 'stops', key) == stopped
    control(admin, task, 'retries', key, 409)
    control(admin, task, 'stops', expected=409)
    assert not worker.run_once()


def test_validation(admin, payload):
    for field, value in [('query', '   '), ('query', 'x' * 201), ('limit', 0), ('limit', 26),
                         ('limit', True), ('url', 'unsupported')]:
        body = dict(payload, parameters={**payload['parameters'], field: value})
        assert admin.post(PATH, json=body).status_code == 422
    assert admin.post(PATH, json=dict(payload, source_id='99999999')).status_code == 422


def test_concurrent_creation_claim_and_commands(admin, payload):
    def race(fn):
        start = Barrier(2, timeout=10)

        def run(i):
            start.wait()
            return fn(i)

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, (0, 1)))

    tasks = race(lambda _: create(admin, payload))
    assert tasks[0] == tasks[1]
    leases = race(lambda _: worker.claim())
    assert leases.count(None) == 1
    current = detail(admin, tasks[0])
    with TestClient(app, headers=WEB, client=(name(), 50001)) as other:
        other.headers.update(csrf(login(other, create_account(role='ADMIN'))))

        def change(i):
            endpoint = PATH + '/' + current['task_id'] + ('/stops' if i else '/pauses')
            return (admin, other)[i].post(endpoint, json={
                'command_key': uuid4().hex, 'expected_version': current['version']}).status_code

        assert sorted(race(change)) == [200, 409]
    assert not worker.step(*next(lease for lease in leases if lease))


@pytest.mark.parametrize(('message', 'error'), [
    ('DBLP rate limit reached. Respect Retry-After before retrying.', 'RATE_LIMITED'),
    ('DBLP requires interactive verification on this network.', 'SOURCE_VERIFICATION_REQUIRED'),
])
def test_dblp_restrictions(admin, payload, monkeypatch, message, error):
    def limited(*args):
        raise RuntimeError(message)

    monkeypatch.setattr(collect, 'fetch_dblp', limited)
    task = create(admin, dblp_payload(payload))
    assert worker.run_once()
    failed = detail(admin, task)
    assert failed['error_code'] == error and failed['status'] == 'FAILED'
    assert not worker.claim()


def test_pause_during_retry_keeps_checkpoint_and_budget(admin, payload, monkeypatch):
    clock = collect.now()
    monkeypatch.setattr(collect, 'now', lambda: clock)
    offsets = []

    def pages(source, params, offset):
        offsets.append(offset)
        if len(offsets) in (2, 3):
            raise TimeoutError
        return [sample(70 + offset)], offset == 1

    monkeypatch.setattr(worker, 'fetch_page', pages)
    task = create(admin, payload)
    assert worker.run_once()
    assert offsets == [0] and not worker.claim()
    clock += timedelta(seconds=2)
    assert worker.run_once()
    waiting = detail(admin, task)
    assert waiting['status'] == 'RETRYING' and waiting['processed'] == 1
    paused = control(admin, waiting, 'pauses')
    assert paused['status'] == 'PAUSED'
    t = db.tables()['ingestion_task']
    with db.engine().connect() as conn:
        row = conn.execute(select(t).where(t.c.id == int(task['task_id']))).one()
        assert row.next_retry_at is None and row.retry_count == 1
    clock += timedelta(minutes=2)
    assert not worker.claim()
    assert control(admin, paused, 'resumptions')['run_id'] == task['run_id']
    assert worker.run_once()
    clock += timedelta(minutes=1)
    assert not worker.claim()
    clock += timedelta(minutes=1)
    assert worker.run_once()
    done = detail(admin, task)
    assert offsets == [0, 1, 1, 1]
    assert done['status'] == 'SUCCEEDED' and done['progress']['published'] == 2


def test_stop_while_waiting_for_retry(admin, payload, monkeypatch):
    def timeout(*args):
        raise TimeoutError

    monkeypatch.setattr(collect, 'fetch_openalex', timeout)
    task = create(admin, payload)
    assert worker.run_once()
    waiting = detail(admin, task)
    assert waiting['status'] == 'RETRYING'
    assert control(admin, waiting, 'stops')['status'] == 'STOPPED'
    later = collect.now() + timedelta(days=1)
    monkeypatch.setattr(collect, 'now', lambda: later)
    assert not worker.claim()


def test_resume_after_pause_timeout_and_crash(admin, payload, monkeypatch):
    clock = collect.now()
    monkeypatch.setattr(collect, 'now', lambda: clock)
    offsets = []

    def pages(source, params, offset):
        assert source == 'openalex' and params == dict(query='software engineering', limit=10)
        offsets.append(offset)
        if offsets == [0, 2]:
            raise httpx.ReadTimeout('模拟超时')
        return [sample(offset + 1), sample(offset + 2)], offset == 2

    monkeypatch.setattr(worker, 'fetch_page', pages)
    task = create(admin, payload)
    lease = worker.claim()
    assert not worker.claim()
    assert worker.step(*lease) and worker.step(*lease)
    running = detail(admin, task)
    assert running['processed'] == 1 and running['status'] == 'RUNNING'
    paused = control(admin, running, 'pauses')
    assert paused['status'] == 'PAUSED'
    assert not worker.step(*lease) and not worker.claim()
    control(admin, running, 'stops', expected=409)
    resumed = control(admin, paused, 'resumptions')
    assert resumed['task_id'] == task['task_id'] and resumed['run_id'] == task['run_id']
    assert worker.run_once()
    assert offsets == [0] and detail(admin, task)['processed'] == 2
    assert not worker.claim()
    clock += timedelta(seconds=2)
    assert worker.run_once()
    retry = detail(admin, task)
    assert (retry['processed'], retry['status'], retry['error_code']) == (2, 'RETRYING', 'TIMEOUT')
    assert not worker.claim()
    clock += timedelta(minutes=1)
    old = worker.claim()
    assert worker.step(*old) and worker.step(*old)
    assert detail(admin, task)['processed'] == 3
    clock += worker.LEASE + timedelta(seconds=1)
    replacement = worker.claim()
    assert not worker.step(*old)
    assert not worker.step(*replacement)
    result = detail(admin, task)
    assert result['status'] == 'SUCCEEDED' and result['error_code'] is None
    assert result['processed'] == result['progress']['published'] == result['total'] == 4
    assert offsets == [0, 2, 2]
    t = db.tables()
    rev, raw = t['source_record_revision'], t['source_record']
    with db.engine().connect() as conn:
        ids = conn.scalars(select(raw.c.external_id).select_from(raw.join(rev, raw.c.id == rev.c.source_record_id))
                           .where(rev.c.run_id == task['run_id'])).all()
        assert sorted(ids) == [sample(i)['id'] for i in range(1, 5)]


def test_retry_schedule_and_manual_replay(admin, payload, monkeypatch):
    clock = collect.now()
    monkeypatch.setattr(collect, 'now', lambda: clock)

    def timeout(*args):
        raise TimeoutError('不可返回的内部信息')

    monkeypatch.setattr(collect, 'fetch_openalex', timeout)
    task = create(admin, payload)
    for delay in (1, 2, 4, 8):
        assert worker.run_once()
        row = detail(admin, task)
        assert row['status'] == 'RETRYING' and row['error_code'] == 'TIMEOUT'
        clock += timedelta(minutes=delay, seconds=-1)
        assert not worker.claim()
        clock += timedelta(seconds=1)
    assert worker.run_once()
    failed = detail(admin, task)
    assert failed['status'] == 'FAILED' and '内部信息' not in str(failed)
    key = uuid4().hex
    pending = control(admin, failed, 'retries', key)
    assert pending == control(admin, failed, 'retries', key)
    monkeypatch.setattr(collect, 'fetch_openalex', lambda *_: [])
    assert not worker.claim()
    clock += timedelta(seconds=2)
    assert worker.run_once()
    done = detail(admin, task)
    assert done['total'] == done['processed'] == 0 and done['status'] == 'SUCCEEDED'


def test_stop_during_fetch(admin, payload, monkeypatch):
    task = create(admin, payload)

    def fetch(*args):
        control(admin, detail(admin, task), 'stops')
        return [sample(5)]

    monkeypatch.setattr(collect, 'fetch_openalex', fetch)
    assert worker.run_once()
    stopped = detail(admin, task)
    assert stopped['status'] == 'STOPPED' and stopped['processed'] == 0
    control(admin, stopped, 'resumptions', expected=409)


def test_revoke_between_records(admin, payload, monkeypatch):
    monkeypatch.setattr(collect, 'fetch_openalex', lambda *_: [sample(6), sample(7)])
    task = create(admin, payload)
    lease = worker.claim()
    assert worker.step(*lease) and worker.step(*lease)
    source = db.tables()['data_source']
    stmt = update(source).where(source.c.id == int(payload['source_id']))
    try:
        with db.engine().begin() as conn:
            conn.execute(stmt.values(license_status='DENIED'))
        assert not worker.step(*lease)
        failed = detail(admin, task)
        assert failed['processed'] == 1 and failed['error_code'] == 'SOURCE_DISABLED'
        control(admin, failed, 'retries', expected=409)
        assert admin.post(PATH, json=dict(payload, request_key=uuid4().hex)).status_code == 422
        assert payload['source_id'] not in {s['source_id'] for s in admin.get(SOURCES).json()['items']}
    finally:
        with db.engine().begin() as conn:
            conn.execute(stmt.values(license_status='APPROVED'))


def test_row_rollback_and_counts(admin, payload, monkeypatch):
    original = collect.import_record

    def reject_after_write(conn, tables, work, *args):
        result = original(conn, tables, work, *args)
        if work == sample(10):
            raise ValueError('模拟写入后出错')
        return result

    monkeypatch.setattr(collect, 'import_record', reject_after_write)
    records = [sample(8), sample(8), dict(sample(9), title=''), sample(10), sample(11)]
    monkeypatch.setattr(collect, 'fetch_openalex', lambda *_: records)
    task = create(admin, payload)
    assert worker.run_once()
    result = detail(admin, task)
    assert result['progress'] == dict(published=2, unchanged=1, review_required=1, failed=1)
    assert result['processed'] == result['total'] == 5 and result['error_code'] == 'RECORD_INVALID'
    raw = db.tables()['source_record']
    with db.engine().connect() as conn:
        assert conn.scalar(select(func.count()).select_from(raw).where(raw.c.external_id == sample(10)['id'])) == 0


def test_malformed_nested_record_does_not_block_next_row(admin, payload, monkeypatch):
    rows = [dict(sample(81), authorships=[None]), dict(sample(82), open_access={'is_oa': []}),
            dict(sample(83), primary_location={'source': 'invalid'}), sample(84)]
    monkeypatch.setattr(collect, 'fetch_openalex', lambda *_: rows)
    task = create(admin, payload)
    assert worker.run_once()
    result = detail(admin, task)
    assert result['status'] == 'SUCCEEDED' and result['error_code'] == 'RECORD_INVALID'
    assert result['progress'] == dict(published=1, unchanged=0, review_required=0, failed=3)
    assert result['processed'] == result['total'] == 4


def test_online_task_applies_paper_quality_rules(admin, payload, monkeypatch):
    records = [dict(sample(51), publication_date='2025-02-29'),
               dict(sample(52), source_url='http://example.invalid/test'),
               dict(sample(53), extra={'email': 'synthetic@example.invalid'}),
               dict(sample(54), title='  <b>ＡＢ</b>：   检索²  ')]
    monkeypatch.setattr(collect, 'fetch_openalex', lambda *_: records)
    task = create(admin, payload)
    assert worker.run_once()
    result = detail(admin, task)
    assert result['progress'] == dict(published=1, unchanged=0, review_required=3, failed=0)
    t = db.tables()
    raw, links, paper = t['source_record'], t['achievement_source'], t['achievement']
    with db.engine().connect() as conn:
        published = conn.execute(select(raw.c.external_id, paper.c.title).select_from(
            raw.join(links).join(paper)).where(raw.c.task_id == int(task['task_id']))).all()
        assert published == [(records[3]['id'], 'AB: 检索²')]


def test_failure_before_commit_reuses_snapshot_on_retry(admin, payload, monkeypatch):
    original = collect.import_record
    attempts = []

    def fail_once(conn, tables, work, *args):
        attempts.append(work['id'])
        result = original(conn, tables, work, *args)
        if len(attempts) == 2:
            raise RuntimeError('模拟提交前故障')
        return result

    monkeypatch.setattr(collect, 'import_record', fail_once)
    monkeypatch.setattr(collect, 'fetch_openalex', lambda *_: [sample(12), sample(13)])
    task = create(admin, payload)
    assert worker.run_once()
    failed = detail(admin, task)
    assert failed['status'] == 'FAILED' and failed['processed'] == 1
    monkeypatch.setattr(collect, 'fetch_openalex', lambda *_: pytest.fail('不应重新拉取已保存的页'))
    control(admin, failed, 'retries')
    assert worker.run_once()
    result = detail(admin, task)
    assert result['status'] == 'SUCCEEDED' and result['progress']['published'] == 2
    assert attempts == [sample(i)['id'] for i in (12, 13, 13)]
