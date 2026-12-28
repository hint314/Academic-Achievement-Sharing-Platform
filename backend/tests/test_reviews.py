import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app import auth, batch_import, collect, db
from app import reviews
from app.main import app
from factories import WEB, csrf, create_account, login, name

pytestmark = pytest.mark.usefixtures('isolated_mysql_module')
EXAMPLES = Path(__file__).resolve().parents[2] / 'docs' / 'examples'


@pytest.fixture(autouse=True)
def raw_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(collect, 'ROOT', tmp_path / 'backend')
    return tmp_path


@pytest.fixture(scope='module')
def review_admin(isolated_mysql_module):
    return create_account(role='ADMIN')


@contextmanager
def logged_client(application, account):
    with TestClient(application, headers=WEB, client=(name(), 50000)) as client:
        session = login(client, account)
        client.headers.update(csrf(session))
        yield client


def sample_work(**fields):
    return {
        'id': f'https://openalex.org/W{uuid.uuid4().int}', 'title': '复核模块模拟论文',
        'type': 'article', 'publication_year': 2025, 'synthetic': True,
        'primary_topic': {'id': 'https://openalex.org/T9931000001', 'display_name': '模拟复核领域'},
        **fields,
    }


def dblp_work(doi, **fields):
    return {
        'id': f'https://dblp.org/rec/test/{uuid.uuid4().hex}', 'title': '另一来源的同一论文',
        'type': 'article', 'publication_year': 2025, 'doi': doi, 'synthetic': True,
        'authorships': [], **fields,
    }


def write_batch(directory, rows, **fields):
    directory.mkdir(parents=True, exist_ok=True)
    metadata = json.loads((EXAMPLES / 'manifest.json').read_text(encoding='utf-8'))
    metadata.update(batch_id=uuid.uuid4().hex, count=len(rows))
    metadata.update(fields)
    manifest = directory / 'manifest.json'
    manifest.write_text(json.dumps(metadata), encoding='utf-8')
    (directory / 'records.jsonl').write_text(
        '\n'.join(json.dumps(row) for row in rows) + '\n', encoding='utf-8'
    )
    return manifest


def import_one(directory, work, source='openalex'):
    return batch_import.import_batch(write_batch(directory, [work], source=source))['rows'][0]


def action(client, review_id, *, decision='approve', version='1', key=None, reason='已核对稳定标识与来源证据'):
    return client.post(f'/api/admin/reviews/{review_id}/actions', json={
        'command_key': key or 'review-' + uuid.uuid4().hex,
        'expected_version': version, 'action': decision, 'reason': reason,
    })


def create_duplicate(tmp_path):
    doi = f'10.1063/{uuid.uuid4().hex}'
    first = import_one(tmp_path / 'first', sample_work(doi='https://doi.org/' + doi.upper()))
    second = import_one(tmp_path / 'second', dblp_work(doi), source='dblp')
    assert first['status'] == 'published'
    assert second['status'] == 'review_required' and second['issues'] == ['CANDIDATE_DUPLICATE']
    return doi, first, second


def create_source_change(tmp_path, changed_title='来源后来修改的标题'):
    original = sample_work()
    first = import_one(tmp_path / 'original', original)
    changed = import_one(tmp_path / 'changed', {**original, 'title': changed_title})
    assert first['status'] == 'published'
    assert changed['status'] == 'review_required'
    assert changed['issues'] == ['SOURCE_CHANGED_REVIEW_REQUIRED']
    return original, first, changed


def test_published_review_contract():
    paths = app.openapi()['paths']
    queue = '/api/admin/reviews'
    detail = queue + '/{review_id}'
    decision = paths[detail + '/actions']['post']
    for operation in (paths[queue]['get'], paths[detail]['get'], decision):
        assert operation['x-access'] == '管理员'
        assert {'401', '403'} <= operation['responses'].keys()
    assert {'404', '409', '422'} <= decision['responses'].keys()
    headers = {p['name'] for p in decision['parameters'] if p['in'] == 'header' and p['required']}
    assert {'X-CSRF-Token', 'X-AASP-Client'} <= headers


def test_only_review_admins_can_access_supported_queue(tmp_path, review_admin):
    unsupported = sample_work(primary_topic=None)
    row = import_one(tmp_path, unsupported)
    assert row['issues'] == ['CLASSIFICATION_REQUIRED']
    review_id = int(row['etl_result_id'])

    with TestClient(app, headers=WEB) as anonymous:
        assert anonymous.get('/api/admin/reviews').status_code == 401
    ordinary = create_account()
    with logged_client(app, ordinary) as user:
        assert user.get('/api/admin/reviews').status_code == 403
        assert user.get(f'/api/admin/reviews/{review_id}').status_code == 403
        assert action(user, review_id).status_code == 403
    with logged_client(app, review_admin) as admin:
        assert admin.get('/api/admin/reviews').status_code == 200
        assert admin.get(f'/api/admin/reviews/{review_id}').status_code == 404
        assert admin.get('/api/admin/reviews').json()['items'] == []


def test_candidate_duplicate_approval_adds_source_without_overwriting_canonical(
    tmp_path, review_admin,
):
    doi, first, candidate = create_duplicate(tmp_path)
    review_id = int(candidate['etl_result_id'])
    with logged_client(app, review_admin) as admin:
        listing = admin.get('/api/admin/reviews?status=REVIEW_REQUIRED&kind=CANDIDATE_DUPLICATE')
        assert listing.status_code == 200
        assert any(item['id'] == str(review_id) for item in listing.json()['items'])
        detail = admin.get(f'/api/admin/reviews/{review_id}').json()
        assert detail['kind'] == 'CANDIDATE_DUPLICATE'
        assert detail['current']['title'] == detail['current']['title'].strip()
        assert detail['proposed']['title'] == '另一来源的同一论文'
        assert detail['approvable'] is True
        assert detail['protected_fields'] == []

        before = admin.get('/api/statistics').json()['total']
        token = admin.headers.pop('X-CSRF-Token')
        assert action(admin, review_id).status_code == 403
        admin.headers['X-CSRF-Token'] = token
        command_key = 'review-candidate-approve-001'
        response = action(admin, review_id, key=command_key)
        assert response.status_code == 200, response.text
        receipt = response.json()
        assert receipt == {'id': str(review_id), 'status': 'PASSED', 'version': '2'}
        replay = action(admin, review_id, key=command_key)
        assert replay.status_code == 200 and replay.json() == receipt
        assert action(admin, review_id, key=command_key, reason='同一操作标识的另一份理由').status_code == 409
        assert action(admin, review_id).status_code == 409

        t = db.tables()
        with db.engine().connect() as connection:
            canonical = connection.execute(select(t['achievement']).where(
                t['achievement'].c.canonical_key == doi
            )).one()
            source_count = connection.scalar(select(func.count()).select_from(
                t['achievement_source']
            ).where(t['achievement_source'].c.achievement_id == canonical.id))
            assert source_count == 2
            assert canonical.title == '复核模块模拟论文'
            assert canonical.version == 2
            assert connection.scalar(select(func.count()).select_from(
                t['achievement_revision']
            ).where(t['achievement_revision'].c.achievement_id == canonical.id)) == 2
            assert connection.scalar(select(func.count()).select_from(t['review_command']).where(
                t['review_command'].c.review_id == review_id
            )) == 1
            assert connection.scalar(select(t['etl_record_result'].c.review_reason).where(
                t['etl_record_result'].c.id == review_id
            )) == '已核对稳定标识与来源证据'

        public = admin.get(f"/api/achievements/{canonical.id}")
        assert public.status_code == 200
        assert admin.get('/api/statistics').json()['total'] == before
        assert {item['name'] for item in public.json()['sources']} == {'OpenAlex', 'DBLP'}


def test_same_title_with_different_stable_records_is_not_merged(tmp_path, review_admin):
    title = '同名但不误合并-' + uuid.uuid4().hex
    left = import_one(tmp_path / 'left', sample_work(title=title))
    right = import_one(tmp_path / 'right', sample_work(title=title))
    assert left['status'] == right['status'] == 'published'
    t = db.tables()
    with db.engine().connect() as connection:
        assert connection.scalar(select(func.count()).select_from(t['achievement']).where(
            t['achievement'].c.title == title
        )) == 2
        assert connection.scalar(select(func.count()).select_from(t['etl_record_result']).where(
            t['etl_record_result'].c.id.in_([
                int(left['etl_result_id']), int(right['etl_result_id'])
            ]), t['etl_record_result'].c.status == 'REVIEW_REQUIRED'
        )) == 0
    with logged_client(app, review_admin) as admin:
        items = admin.get('/api/admin/reviews?page_size=100').json()['items']
        assert not {str(left['etl_result_id']), str(right['etl_result_id'])} & {
            item['id'] for item in items
        }


def test_source_change_rejection_preserves_old_version(tmp_path, review_admin):
    original, first, changed = create_source_change(tmp_path)
    review_id = int(changed['etl_result_id'])
    with logged_client(app, review_admin) as admin:
        detail = admin.get(f'/api/admin/reviews/{review_id}').json()
        assert detail['kind'] == 'SOURCE_CHANGE'
        assert detail['current']['title'] == original['title']
        assert detail['proposed']['title'] == '来源后来修改的标题'
        assert action(admin, review_id, version='999').status_code == 409
        rejected = action(admin, review_id, decision='reject', reason='来源证据不足以替换当前版本')
        assert rejected.json()['status'] == 'REJECTED'
        assert action(admin, review_id, decision='approve').status_code == 409

        t = db.tables()
        with db.engine().connect() as connection:
            achievement = connection.execute(select(t['achievement']).where(
                t['achievement'].c.id == t['achievement_source'].c.achievement_id,
                t['achievement_source'].c.source_record_id == int(first['source_record_id']),
            )).one()
            assert achievement.title == original['title']
            assert achievement.version == 1
            assert connection.scalar(select(func.count()).select_from(
                t['update_record']
            ).where(t['update_record'].c.target_id == achievement.id)) == 0
        public = admin.get(f"/api/achievements/{achievement.id}").json()
        assert public['title'] == original['title']


def test_source_change_approval_versions_changes_and_respects_manual_protection(
    tmp_path, review_admin,
):
    original = sample_work(title='受保护的原题名', publication_year=2024)
    first = import_one(tmp_path / 'original', original)
    changed = import_one(tmp_path / 'changed', {
        **original, 'title': '未经保护的新题名', 'publication_year': 2026,
    })
    review_id = int(changed['etl_result_id'])
    t = db.tables()
    with db.engine().begin() as connection:
        achievement_id = connection.scalar(select(t['achievement_source'].c.achievement_id).where(
            t['achievement_source'].c.source_record_id == int(first['source_record_id'])
        ))
        connection.execute(update(t['achievement']).where(
            t['achievement'].c.id == achievement_id
        ).values(manual_protections={'title': True}))
    with logged_client(app, review_admin) as admin:
        before = admin.get(f'/api/admin/reviews/{review_id}').json()
        assert before['protected_fields'] == ['title']
        assert before['approvable'] is True
        response = action(admin, review_id)
        assert response.status_code == 200, response.text
        assert response.json()['status'] == 'PASSED'
        with db.engine().connect() as connection:
            achievement = connection.execute(select(t['achievement']).where(
                t['achievement'].c.id == achievement_id
            )).one()
            assert achievement.title == '受保护的原题名'
            assert achievement.year == 2026
            assert achievement.version == 2
            paths = connection.execute(select(t['update_record'].c.field_path).where(
                t['update_record'].c.target_id == achievement_id
            )).scalars().all()
            assert paths == ['year']
            assert connection.scalar(select(func.count()).select_from(t['outbox_event']).where(
                t['outbox_event'].c.achievement_id == achievement_id,
                t['outbox_event'].c.aggregate_version == 2,
            )) == 1
        public = admin.get(f'/api/achievements/{achievement_id}').json()
        assert public['title'] == '受保护的原题名' and public['year'] == 2026


def test_stale_revision_cannot_replace_newer_source_data(tmp_path, review_admin):
    first_work = sample_work(title='第一版')
    import_one(tmp_path / 'first', first_work)
    older = import_one(tmp_path / 'older', {**first_work, 'title': '较早的待复核版本'})
    newer = import_one(tmp_path / 'newer', {**first_work, 'title': '最新的待复核版本'})
    old_id, new_id = int(older['etl_result_id']), int(newer['etl_result_id'])
    with logged_client(app, review_admin) as admin:
        detail = admin.get(f'/api/admin/reviews/{old_id}').json()
        assert detail['approvable'] is False
        assert 'REVIEW_STALE' in detail['blocking_reasons']
        assert action(admin, old_id).status_code == 409
        assert action(admin, old_id, decision='reject', reason='已被后续来源版本取代').status_code == 200
        assert action(admin, new_id).status_code == 200
        t = db.tables()
        with db.engine().connect() as connection:
            assert connection.execute(select(t['achievement']).where(
                t['achievement'].c.id == t['achievement_source'].c.achievement_id,
                t['achievement_source'].c.source_record_id == int(older['source_record_id']),
            )).one().title == '最新的待复核版本'


def test_revoked_source_can_be_rejected_but_not_approved(tmp_path, review_admin):
    _, _, changed = create_source_change(tmp_path)
    review_id = int(changed['etl_result_id'])
    t = db.tables()
    with db.engine().begin() as connection:
        connection.execute(update(t['data_source']).where(
            t['data_source'].c.name == 'OpenAlex'
        ).values(license_status='DENIED'))
    try:
        with logged_client(app, review_admin) as admin:
            detail = admin.get(f'/api/admin/reviews/{review_id}').json()
            assert 'SOURCE_NOT_APPROVED' in detail['blocking_reasons']
            assert action(admin, review_id).status_code == 409
            assert action(admin, review_id, decision='reject', reason='来源许可已撤销').json()['status'] == 'REJECTED'
    finally:
        with db.engine().begin() as connection:
            connection.execute(update(t['data_source']).where(
                t['data_source'].c.name == 'OpenAlex'
            ).values(license_status='APPROVED'))


def test_invalid_changed_fields_can_only_be_rejected(tmp_path, review_admin):
    cases = {
        'YEAR_INVALID': {'publication_year': 1800},
        'DATE_INVALID': {'publication_date': '2025-02-29'},
        'URL_INVALID': {'source_url': 'http://example.invalid'},
        'SENSITIVE_FIELD': {'extra': {'email': 'synthetic@example.invalid'}},
    }
    with logged_client(app, review_admin) as admin:
        for issue, changes in cases.items():
            original = sample_work()
            import_one(tmp_path / issue / 'original', original)
            changed = import_one(tmp_path / issue / 'changed', {**original, 'title': '有效标题', **changes})
            review_id = int(changed['etl_result_id'])
            assert set(changed['issues']) == {issue, 'SOURCE_CHANGED_REVIEW_REQUIRED'}
            detail = admin.get(f'/api/admin/reviews/{review_id}').json()
            assert detail['kind'] == 'SOURCE_CHANGE'
            assert 'PROPOSAL_INVALID' in detail['blocking_reasons']
            assert action(admin, review_id).status_code == 409
            assert action(admin, review_id, decision='reject', reason='异常记录不能发布').status_code == 200


def test_identical_approval_replays_once_and_audit_failure_rolls_back(
    tmp_path, review_admin, monkeypatch,
):
    _, first, changed = create_source_change(tmp_path, '并发重放后的新标题')
    review_id = int(changed['etl_result_id'])
    key = 'review-concurrent-001'

    with logged_client(app, review_admin) as primary:
        token = primary.cookies.get(auth.COOKIE)
        csrf_value = primary.headers['X-CSRF-Token']

        def approve_once():
            with TestClient(
                app, headers={**WEB, 'X-CSRF-Token': csrf_value},
                cookies={auth.COOKIE: token}, client=(name(), 50000),
            ) as client:
                return action(client, review_id, key=key).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(lambda _: approve_once(), range(2)))
        assert statuses == [200, 200]
        t = db.tables()
        with db.engine().connect() as connection:
            assert connection.scalar(select(func.count()).select_from(t['review_command']).where(
                t['review_command'].c.review_id == review_id
            )) == 1
            achievement_id = connection.scalar(select(t['achievement_source'].c.achievement_id).where(
                t['achievement_source'].c.source_record_id == int(first['source_record_id'])
            ))
            assert connection.scalar(select(t['achievement'].c.version).where(
                t['achievement'].c.id == achievement_id
            )) == 2

        _, _, rollback_row = create_source_change(tmp_path / 'rollback', '审计失败时不能发布')
        rollback_id = int(rollback_row['etl_result_id'])
        original_audit = reviews.audit

        def fail_audit(*args, **kwargs):
            raise RuntimeError('模拟审计写入失败')

        monkeypatch.setattr(reviews, 'audit', fail_audit)
        with pytest.raises(RuntimeError, match='审计写入失败'):
            action(primary, rollback_id, key='review-rollback-001')
        with db.engine().connect() as connection:
            assert connection.execute(select(t['etl_record_result']).where(
                t['etl_record_result'].c.id == rollback_id
            )).one().status == 'REVIEW_REQUIRED'
            assert connection.scalar(select(func.count()).select_from(t['review_command']).where(
                t['review_command'].c.review_id == rollback_id
            )) == 0
        monkeypatch.setattr(reviews, 'audit', original_audit)
        assert action(primary, rollback_id, key='review-rollback-001').status_code == 200

def test_undo_last_source_requires_matching_revision(tmp_path, review_admin):
    doi, _, candidate = create_duplicate(tmp_path)
    rid = int(candidate['etl_result_id'])
    with logged_client(app, review_admin) as admin:
        assert action(admin, rid).status_code == 200
        t = db.tables()
        with db.engine().connect() as conn:
            key = conn.scalar(select(t['achievement'].c.id).where(t['achievement'].c.canonical_key == doi))
        path = f'/api/admin/catalog/works/{key}/undo-source'
        body = dict(version=2, review_id=rid, reason='复核时发现归属存疑')
        assert admin.post(path, json=dict(body, version=1)).status_code == 409
        assert admin.post(path, json=dict(body, review_id=rid+10000)).status_code == 409
        response = admin.post(path, json=body)
        assert response.status_code == 200, response.text
        assert admin.post(path, json=body).status_code == 409
        assert len(admin.get(f'/api/achievements/{key}').json()['sources']) == 1
        assert admin.get(f'/api/admin/reviews/{rid}').json()['status'] == 'REVIEW_REQUIRED'
        assert action(admin, rid, version='3').status_code == 200
        assert len(admin.get(f'/api/achievements/{key}').json()['sources']) == 2
