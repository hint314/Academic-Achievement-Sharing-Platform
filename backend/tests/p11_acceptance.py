"""显式运行的真实数据验收，依赖 3 号快照。复现步骤见 docs/p11-acceptance.md。"""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import batch_import, cli, collect, collection_executor, db, quality
from app.main import app
from factories import WEB, create_account, csrf, login

ROOT = Path(__file__).resolve().parents[2]
INPUT = ROOT / 'runtime' / 'p11-input'


@pytest.fixture(scope='module')
def manifests():
    if not (INPUT / 'index.json').is_file():
        pytest.fail('缺少 runtime/p11-input，请先按 docs/p11-acceptance.md 生成 500 条真实样本')
    subprocess.run([sys.executable, ROOT / 'scripts/verify_papers.py', INPUT,
                    '--cache', ROOT / 'runtime/openalex-cache'], check=True)
    index = json.loads((INPUT / 'index.json').read_bytes())
    assert index['selected'] == 500
    return [INPUT / name / 'manifest.json' for name in index['batches']]


@pytest.fixture
def public_api(fresh_mysql, tmp_path, monkeypatch):
    assert db.engine().url.database.startswith('aasp_test_')
    monkeypatch.setattr(collect, 'ROOT', tmp_path / 'backend')
    with TestClient(app) as client:
        yield client


def read(client, path, **params):
    response = client.get('/api/' + path, params=params)
    assert response.status_code == 200, (path, response.status_code)
    return response.json()


def check_batch(manifest, tmp_path, replay):
    receipt = batch_import.import_batch(manifest)
    expected = 'unchanged' if replay else 'published'
    assert receipt['progress'][expected] == receipt['total'] == 50, receipt['progress']
    folder = tmp_path / ('replay' if replay else 'first') / manifest.parent.name
    folder.mkdir(parents=True)
    report = folder / 'receipt.json'
    report.write_text(json.dumps(receipt), encoding='utf-8')
    quality.run_batch(manifest, folder / 'quality', 2026, report)
    result = json.loads((folder / 'quality/reconciliation.json').read_bytes())
    assert result['comparison'] == {('UNCHANGED' if replay else 'MATCH'): 50}
    return [(r['source_record_id'], r['source_revision_id'], r['etl_result_id']) for r in receipt['rows']]


def test_real_batches_replay_and_public_visibility(public_api, manifests, tmp_path):
    client = public_api
    assert read(client, 'statistics')['total'] == 0
    works = [json.loads(line) for path in manifests
             for line in path.with_name('records.jsonl').read_bytes().splitlines()]
    first = [check_batch(path, tmp_path, False) for path in manifests]
    assert [check_batch(path, tmp_path, True) for path in manifests] == first

    # 以快照原始行独立计算分布和证据摘要，避免用接口自己的结果做期望值。
    expected = {w['id']: w for w in works}
    t = db.tables()
    raw, field = t['source_record'], t['research_field']
    with db.engine().connect() as conn:
        records = conn.execute(select(raw.c.external_id, raw.c.content_hash, raw.c.raw_object_key)).all()
        fields = {row.code: str(row.id) for row in conn.execute(select(field.c.code, field.c.id))}
    assert len(records) == len(expected) == 500
    for record in records:
        data = (tmp_path / record.raw_object_key).read_bytes()
        assert hashlib.sha256(data).hexdigest() == record.content_hash
        assert json.loads(data) == expected[record.external_id]

    years = Counter(w['publication_year'] for w in works)
    topics = Counter(fields['OA:' + w['primary_topic']['id'].rsplit('/', 1)[-1]] for w in works)
    stats = read(client, 'statistics')
    assert stats['total'] == 500 and stats['by_type'] == {'paper': 500}
    assert {r['year']: r['count'] for r in stats['by_year']} == years
    assert {r['key']: r['count'] for r in stats['by_field']} == topics
    items = []
    for page in range(1, 6):
        result = read(client, 'achievements', page_size=100, page=page)
        assert result['total'] == 500 and len(result['items']) == 100
        items.extend(result['items'])
    assert len({r['id'] for r in items}) == 500 and not any(r['synthetic'] for r in items)
    assert items == sorted(items, key=lambda r: (-r['year'], int(r['id'])))
    key, count = topics.most_common(1)[0]
    matches = read(client, 'achievements', field_id=key, achievement_type='paper')
    assert matches['total'] == count
    item = matches['items'][0]
    detail_path = 'achievements/' + item['id']
    detail = read(client, detail_path)
    original = expected[detail['sources'][0]['url']]
    assert fields['OA:' + original['primary_topic']['id'].split('/')[-1]] == key
    assert detail['year'] == original['publication_year']
    portal_path = 'scholars/' + detail['authors'][0]['id']
    assert item['id'] in {r['id'] for r in read(client, portal_path)['items']}

    # 仅在该场景的临时库撤销唯一来源许可，检查缓存和公开接口是否同步隐藏。
    source = t['data_source']
    with db.engine().begin() as conn:
        conn.execute(update(source).where(source.c.name == 'OpenAlex').values(license_status='DENIED'))
    assert read(client, 'achievements')['total'] == read(client, 'statistics')['total'] == 0
    assert client.get('/api/' + detail_path).status_code == 404
    assert read(client, portal_path)['items'] == []
    print(f'500 published, 500 unchanged, {len(years)} years, {len(topics)} fields, top field {count}')


def test_single_work_cli_and_rate_limit(public_api, manifests, monkeypatch, capsys):
    """按 README 的单篇 CLI 路径演练成功、重放与限流，禁止访问网络。"""
    work = json.loads(manifests[0].with_name('records.jsonl').read_bytes().splitlines()[0])
    work_id = work['id'].split('/')[-1]
    requested = []

    def respond(request):
        requested.append(request.url.path)
        if request.url.path == '/works':
            return httpx.Response(429)
        return httpx.Response(200, json=work)

    client_class = httpx.Client
    monkeypatch.setattr(collect, 'network_proxy', lambda: None)
    monkeypatch.setattr(collect.httpx, 'Client', lambda **kw: client_class(
        transport=httpx.MockTransport(respond), trust_env=False, **kw))
    monkeypatch.setattr(sys, 'argv', ['app.cli', 'collect-openalex', '--work-id', work_id, '--limit', '1'])
    for outcome in ('published', 'unchanged'):
        cli.main()
        assert json.loads(capsys.readouterr().out)[outcome] == 1
    monkeypatch.setattr(sys, 'argv', ['app.cli', 'collect-openalex', '--query', 'offline probe'])
    with pytest.raises(RuntimeError, match='rate limit'):
        cli.main()
    assert requested == [f'/works/{work_id}', f'/works/{work_id}', '/works']
    task = db.tables()['ingestion_task']
    with db.engine().connect() as conn:
        statuses = conn.scalars(select(task.c.status).order_by(task.c.id)).all()
    assert statuses == ['SUCCEEDED', 'SUCCEEDED', 'FAILED']
    assert read(public_api, 'statistics')['total'] == 1


@pytest.mark.parametrize('mode', ['snapshot', 'live'] if os.getenv('AASP_P11_LIVE') == '1' else ['snapshot'])
def test_task_to_search_and_statistics(public_api, manifests, monkeypatch, mode):
    # 默认只替换网络读取。显式启用在线验收时，额外执行一次正式搜索，不自动重试。
    if mode == 'snapshot':
        work = json.loads(manifests[0].with_name('records.jsonl').read_bytes().splitlines()[0])
        monkeypatch.setattr(collect, 'fetch_openalex', lambda query, limit: [work])
    with db.engine().begin() as conn:
        _, source_id = collect.ensure_context(conn, db.tables())
    path = '/api/admin/collection-tasks'
    assert public_api.get(path).status_code == 401
    with TestClient(app, headers=WEB) as admin:
        identity = login(admin, create_account(role='ADMIN'))
        payload = dict(source_id=str(source_id), request_key=uuid.uuid4().hex,
                       parameters={'query': 'knowledge graph', 'limit': 1})
        response = admin.post(path, json=payload, headers=csrf(identity))
        assert response.status_code == 202
        task = response.json()
        assert task['status'] == 'PENDING'
        assert collection_executor.run_once()
        final = read(admin, 'admin/collection-tasks/' + task['task_id'])
        print(mode, final['status'], final['error_code'], final['progress'])
        assert final['status'] == 'SUCCEEDED' and final['error_code'] is None, final['error_code']
        assert final['processed'] == final['total'] == final['progress']['published'] == 1
        assert not collection_executor.run_once()
    stats = read(public_api, 'statistics')
    assert stats['total'] == 1
    matches = read(public_api, 'achievements', field_id=stats['by_field'][0]['key'],
                   year=stats['by_year'][0]['year'], achievement_type='paper')
    assert matches['total'] == 1
    detail = read(public_api, 'achievements/' + matches['items'][0]['id'])
    assert detail['sources'][0]['url'].startswith('https://openalex.org/W')
    if mode == 'snapshot':
        assert detail['sources'][0]['url'] == work['id']
        assert detail['year'] == work['publication_year']
    assert detail['synthetic'] is False
