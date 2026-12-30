"""Claims, private evidence, optimistic versions and real concurrent transactions."""
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select

from app import auth, claims, db
from app.main import app
from factories import WEB, create_account, csrf, login, name

CONTACT = 'private-contact@university.example'
NOTE = 'PRIVATE-MATERIAL proof of identity and institutional research affiliation.'
INTERNAL = 'PRIVATE-INTERNAL reviewer note'


def portal():
    t = db.tables()
    with db.engine().begin() as connection:
        scholar_id = connection.execute(insert(t['scholar']).values(name=name())).inserted_primary_key[0]
        portal_id = connection.execute(insert(t['scholar_portal']).values(scholar_id=scholar_id, public=True)).inserted_primary_key[0]
    return {'scholar_id': str(scholar_id), 'portal_id': str(portal_id)}


@pytest.fixture(name='owner')
def owner_fixture(client):
    account = create_account()
    client.headers.update(csrf(login(client, account)))
    return client, account


def submission(person):
    return {'scholar_id': person['scholar_id'], 'request_key': uuid.uuid4().hex,
            'claimed_name': 'Fixture applicant', 'claimed_institution': 'Fixture university',
            'contact': CONTACT, 'note': NOTE,
            'links': [{'label': 'Institutional evidence', 'url': 'https://university.example/staff/fixture'}]}


def submit(client, person=None):
    response = client.post('/api/me/claims', json=submission(person or portal()))
    assert response.status_code == 201, response.text
    return response.json()


def act(client, claim, action, **values):
    return client.post('/api/admin/claims/' + claim['id'] + '/actions', json={
        'command_key': uuid.uuid4().hex, 'expected_version': claim['version'], 'action': action,
        'reason': 'Fixture manual evidence checked', 'internal_note': INTERNAL, **values,
    })


def approve(admin, claim):
    verified = act(admin, claim, 'verify')
    assert verified.status_code == 200, verified.text
    approved = act(admin, verified.json(), 'approve')
    assert approved.status_code == 200, approved.text
    return approved.json()


def get_claim(client, claim):
    return client.get('/api/me/claims/' + claim['id']).json()


def supplement(client, claim, note=NOTE + ' revised'):
    return client.post('/api/me/claims/' + claim['id'] + '/materials', json={
        'command_key': uuid.uuid4().hex, 'expected_version': claim['version'], 'note': note,
        'links': [{'label': 'Additional evidence', 'url': 'https://university.example/profile/revised'}],
    })


def test_full_claim_grants_role_without_relogin_and_keeps_evidence_private(owner, admin_client):
    client, account = owner
    person = portal()
    payload = submission(person)
    response = client.post('/api/me/claims', json=payload)
    assert response.status_code == 201
    claim = response.json()
    replay = client.post('/api/me/claims', json=payload)
    assert replay.status_code == 200 and replay.json() == claim
    assert client.post('/api/me/claims', json={**payload, 'contact': 'different@university.example'}).status_code == 409
    assert get_claim(client, claim)['contact'] == CONTACT
    assert client.get('/api/me/claims').json()['items'][0]['id'] == claim['id']
    approved = approve(admin_client, claim)
    assert approved['status'] == 'APPROVED'
    assert client.get('/api/auth/me').json()['account']['role'] == 'SCHOLAR'
    assert client.get('/api/me/portals/' + person['portal_id']).status_code == 200
    assert client.post('/api/me/claims', json=submission(person)).status_code == 409
    public = client.get('/api/scholars/' + person['scholar_id'])
    assert public.json()['claimed'] is True
    for marker in (CONTACT, NOTE, INTERNAL, 'contact_object_key', 'verification_evidence'):
        assert marker not in public.text
    own = client.get('/api/me/claims/' + claim['id'])
    assert INTERNAL not in own.text and 'object_key' not in own.text
    assert INTERNAL in admin_client.get('/api/admin/claims/' + claim['id']).text
    with db.engine().connect() as connection:
        log = db.tables()['audit_log']
        data = connection.execute(select(log.c.details).where(log.c.entity_type == 'claim', log.c.entity_id == claim['id'])).scalars().all()
        assert all(marker not in json.dumps(data) for marker in (CONTACT, NOTE, INTERNAL))


def test_supplements_keep_history_and_block_approval_until_supplied(owner, admin_client):
    client, _ = owner
    claim = submit(client)
    requested = act(admin_client, claim, 'request_materials').json()
    assert act(admin_client, requested, 'verify').status_code == 409
    updated = supplement(client, requested).json()
    assert updated['status'] == 'PENDING_VERIFICATION'
    verified = act(admin_client, updated, 'verify').json()
    requested = act(admin_client, verified, 'request_materials').json()
    assert requested['status'] == 'PENDING_REVIEW'
    assert act(admin_client, requested, 'approve').status_code == 409
    response = supplement(client, requested, NOTE + ' final')
    assert response.status_code == 200
    detail = get_claim(client, claim)
    assert [m['version'] for m in detail['materials']] == [1, 2, 3]
    assert detail['materials'][0]['note'] == NOTE
    assert detail['supplement_requested'] is False
    assert act(admin_client, response.json(), 'approve').status_code == 200


def test_successful_submission_can_replay_after_the_owner_hides_the_portal(owner, admin_client):
    client, _ = owner
    person = portal()
    payload = submission(person)
    claim = client.post('/api/me/claims', json=payload).json()
    approve(admin_client, claim)
    assert client.patch('/api/me/portals/' + person['portal_id'], json={
        'expected_version': '1', 'public': False, 'public_bio': '', 'research_interests': [],
    }).status_code == 200
    replay = client.post('/api/me/claims', json=payload)
    assert replay.status_code == 200 and replay.json()['id'] == claim['id']
    assert replay.json()['status'] == 'APPROVED'
    assert client.post('/api/me/claims', json={**payload, 'contact': 'different@university.example'}).status_code == 409


@pytest.mark.parametrize('verify_first', [False, True])
def test_withdraw_is_terminal_and_releases_portal_for_a_new_application(owner, admin_client, verify_first):
    client, _ = owner
    person = portal()
    claim = submit(client, person)
    if verify_first:
        claim = act(admin_client, claim, 'verify').json()
    command = {'command_key': uuid.uuid4().hex, 'expected_version': claim['version']}
    response = client.post('/api/me/claims/' + claim['id'] + '/withdraw', json=command)
    assert response.status_code == 200 and response.json()['status'] == 'WITHDRAWN'
    assert client.post('/api/me/claims/' + claim['id'] + '/withdraw', json=command).json() == response.json()
    assert supplement(client, response.json()).status_code == 409
    assert act(admin_client, response.json(), 'verify').status_code == 409
    assert submit(client, person)['id'] != claim['id']


@pytest.mark.parametrize('action', ['reject_verification', 'reject'])
def test_rejection_does_not_grant_access(owner, admin_client, action):
    client, _ = owner
    claim = submit(client)
    if action == 'reject':
        claim = act(admin_client, claim, 'verify').json()
    result = act(admin_client, claim, action)
    assert result.status_code == 200 and result.json()['status'] == 'REJECTED'
    assert get_claim(client, claim)['decision_reason']
    assert client.get('/api/auth/me').json()['account']['role'] == 'USER'
    assert client.get('/api/me/portals').json()['items'] == []


def test_other_users_cannot_read_or_modify_claims_and_invalid_inputs_are_redacted(owner, admin_client):
    client, _ = owner
    person = portal()
    claim = submit(client, person)
    with TestClient(app, headers=WEB, client=(name(), 50000)) as other:
        assert other.get('/api/me/claims/' + claim['id']).status_code == 401
        other.headers.update(csrf(login(other, create_account())))
        assert other.get('/api/me/claims/' + claim['id']).status_code == 404
        assert supplement(other, claim).status_code == 404
        assert act(other, claim, 'verify').status_code == 403
        assert other.get('/api/admin/claims').status_code == 403
    payload = submission(portal())
    invalid = client.post('/api/me/claims', json={**payload, 'links': [{'label': 'Bad URL', 'url': 'javascript:alert(1)'}]})
    assert invalid.status_code == 422 and CONTACT not in invalid.text and NOTE not in invalid.text
    assert client.post('/api/me/claims', json={**payload, 'role': 'SCHOLAR'}).status_code == 422
    assert act(admin_client, claim, 'approve').status_code == 409
    assert act(admin_client, claim, 'verify', reason=' ').status_code == 422
    assert act(admin_client, claim, 'verify', expected_version='999').status_code == 409


def test_self_review_and_disabled_applicant_cannot_receive_a_grant(owner, admin_client):
    own = submit(admin_client)
    assert act(admin_client, own, 'verify').status_code == 403
    client, account = owner
    claim = act(admin_client, submit(client), 'verify').json()
    assert admin_client.patch(f"/api/admin/accounts/{account['id']}/status", json={'active': False, 'reason': 'Fixture disabled'}).status_code == 200
    assert act(admin_client, claim, 'approve').status_code == 409
    assert admin_client.get('/api/admin/claims/' + claim['id']).json()['status'] == 'PENDING_REVIEW'


def test_approval_rolls_back_role_authorization_and_command_if_audit_fails(owner, admin_client, monkeypatch):
    client, _ = owner
    claim = act(admin_client, submit(client), 'verify').json()
    original = claims.audit
    def fail(conn, actor_id, entity_id, action, **kwargs):
        if action == 'CLAIM_APPROVE':
            raise RuntimeError('Simulated claim audit failure')
        return original(conn, actor_id, entity_id, action, **kwargs)
    monkeypatch.setattr(claims, 'audit', fail)
    with pytest.raises(RuntimeError, match='Simulated claim audit failure'):
        act(admin_client, claim, 'approve')
    assert get_claim(client, claim)['status'] == 'PENDING_REVIEW'
    assert client.get('/api/auth/me').json()['account']['role'] == 'USER'
    assert client.get('/api/me/portals').json()['items'] == []
    monkeypatch.setattr(claims, 'audit', original)
    assert act(admin_client, claim, 'approve').status_code == 200


def test_submission_audit_failure_leaves_no_private_materials_or_claim(owner, monkeypatch):
    client, _ = owner
    person = portal()
    names = ('claim_application', 'claim_material', 'private_claim_payload')
    def counts():
        with db.engine().connect() as connection:
            return [connection.execute(select(func.count()).select_from(db.tables()[name])).scalar_one() for name in names]
    original = counts()
    def fail(*args, **kwargs):
        raise RuntimeError('Simulated submission audit failure')
    monkeypatch.setattr(claims, 'audit', fail)
    with pytest.raises(RuntimeError, match='Simulated submission audit failure'):
        client.post('/api/me/claims', json=submission(person))
    assert counts() == original


def test_portal_audit_failure_rolls_back_public_fields_and_history(owner, admin_client, monkeypatch):
    client, _ = owner
    person = portal()
    approve(admin_client, submit(client, person))
    path = '/api/me/portals/' + person['portal_id']
    original = client.get(path).json()
    def fail(*args, **kwargs):
        raise RuntimeError('Simulated portal audit failure')
    monkeypatch.setattr(claims, 'audit', fail)
    with pytest.raises(RuntimeError, match='Simulated portal audit failure'):
        client.patch(path, json={'expected_version': original['version'], 'public': False,
                                'public_bio': 'Failed edit', 'research_interests': ['Failed interest'],
                                'homepage_url': 'https://university.example/failed'})
    assert client.get(path).json() == original
    with db.engine().connect() as connection:
        h = db.tables()['update_record']
        assert connection.execute(select(func.count()).select_from(h).where(
            h.c.target_type == 'scholar_portal', h.c.target_id == person['portal_id'],
        )).scalar_one() == 0


def test_authorized_portal_edits_are_versioned_and_private_visibility_is_respected(owner, admin_client):
    client, _ = owner
    person = portal()
    body = {'expected_version': '1', 'public': True, 'public_bio': 'Updated fixture bio',
            'research_interests': ['Software design'], 'homepage_url': 'https://university.example/staff'}
    path = '/api/me/portals/' + person['portal_id']
    assert client.patch(path, json=body).status_code == 403
    approve(admin_client, submit(client, person))
    result = client.patch(path, json=body)
    assert result.status_code == 200 and result.json()['version'] == '2'
    public = client.get('/api/scholars/' + person['scholar_id']).json()
    assert public['public_bio'] == body['public_bio'] and public['interests'] == body['research_interests']
    assert client.patch(path, json=body).status_code == 409
    assert client.patch('/api/me/portals/' + portal()['portal_id'], json=body).status_code == 403
    assert client.patch(path, json={**body, 'expected_version': '2', 'homepage_url': 'javascript:alert(1)'}).status_code == 422
    result = client.patch(path, json={**body, 'expected_version': '2', 'public': False})
    assert result.status_code == 200
    assert client.get('/api/scholars/' + person['scholar_id']).status_code == 404
    assert client.get(path).status_code == 200
    with db.engine().connect() as connection:
        history = db.tables()['update_record']
        assert connection.execute(select(func.count()).select_from(history).where(
            history.c.target_type == 'scholar_portal', history.c.target_id == person['portal_id'], history.c.field_path == 'public_bio',
        )).scalar_one() == 1


def test_concurrent_submissions_have_one_winner_and_no_orphan_materials():
    person = portal()
    accounts = [create_account(), create_account()]
    barrier = threading.Barrier(2)
    def run(account):
        with TestClient(app, headers=WEB, client=(name(), 50000)) as client:
            client.headers.update(csrf(login(client, account)))
            barrier.wait(timeout=10)
            return client.post('/api/me/claims', json=submission(person)).status_code
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(run, accounts)) == [201, 409]
    with db.engine().connect() as connection:
        c = db.tables()['claim_application']
        assert connection.execute(select(func.count()).select_from(c).where(c.c.portal_id == person['portal_id'])).scalar_one() == 1


def test_withdraw_versus_approval_has_one_atomic_winner(owner, admin_client):
    client, _ = owner
    claim = act(admin_client, submit(client), 'verify').json()
    barrier = threading.Barrier(2)
    def run(approve_it):
        barrier.wait(timeout=10)
        if approve_it:
            return act(admin_client, claim, 'approve').status_code
        return client.post('/api/me/claims/' + claim['id'] + '/withdraw', json={
            'command_key': uuid.uuid4().hex, 'expected_version': claim['version'],
        }).status_code
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(run, [True, False])) == [200, 409]
    current = get_claim(client, claim)
    with db.engine().connect() as connection:
        grant = db.tables()['portal_authorization']
        count = connection.execute(select(func.count()).select_from(grant).where(grant.c.claim_id == claim['id'])).scalar_one()
        assert count == (1 if current['status'] == 'APPROVED' else 0)
    assert client.get('/api/auth/me').json()['account']['role'] == ('SCHOLAR' if current['status'] == 'APPROVED' else 'USER')


def test_identical_concurrent_approval_replays_once(owner, admin_client, admin_session):
    client, _ = owner
    claim = act(admin_client, submit(client), 'verify').json()
    token, session = admin_session
    payload = {'command_key': uuid.uuid4().hex, 'expected_version': claim['version'],
               'action': 'approve', 'reason': 'Fixture approval'}
    barrier = threading.Barrier(2)
    def run(_):
        with TestClient(app, headers={**WEB, **csrf(session)}, cookies={auth.COOKIE: token}) as browser:
            barrier.wait(timeout=10)
            return browser.post('/api/admin/claims/' + claim['id'] + '/actions', json=payload)
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(run, range(2)))
    assert [r.status_code for r in responses] == [200, 200]
    assert responses[0].json() == responses[1].json()
    with db.engine().connect() as connection:
        log = db.tables()['audit_log']
        assert connection.execute(select(func.count()).select_from(log).where(
            log.c.entity_type == 'claim', log.c.entity_id == claim['id'], log.c.action == 'CLAIM_APPROVE',
        )).scalar_one() == 1


def test_admin_directory_filters_across_pages_and_keeps_personal_lists_private(owner, admin_client):
    client, account = owner
    login_name = account['login_name']
    disabled = create_account(active=False)
    accounts = '/api/admin/accounts'
    for record, active in [(account, True), (disabled, False)]:
        params = {'q': record['login_name'].upper(), 'active': active}
        data = admin_client.get(accounts, params=params).json()
        assert data['total'] == 1 and data['items'][0]['id'] == str(record['id'])
        assert admin_client.get(accounts, params={**params, 'active': not active}).json()['total'] == 0
    assert admin_client.get(accounts, params={'q': '%'}).json()['total'] == 0
    assert admin_client.get(accounts, params={'q': 'x'*41}).status_code == 422
    url = '/api/admin/claims'
    claims_for_user = [submit(client), submit(client)]
    pages = [admin_client.get(url, params={'q': login_name, 'page_size': 1, 'page': n,
                                         'status': 'PENDING_VERIFICATION'}).json() for n in (1, 2)]
    assert [page['total'] for page in pages] == [2, 2]
    assert {page['items'][0]['id'] for page in pages} == {item['id'] for item in claims_for_user}
    row = pages[0]['items'][0]
    assert row['applicant_login'] == login_name and row['claimed_institution'] == 'Fixture university'
    for q in [row['scholar_name'], 'Fixture university', 'Fixture applicant']:
        assert admin_client.get(url, params={'q': q}).json()['total'] > 0
    assert admin_client.get(url, params={'q': '%'}).json()['total'] == 0
    assert admin_client.get(url, params={'q': 'a'*101}).status_code == 422
    assert not {'contact', 'materials', 'internal_note'} & row.keys()
    assert 'applicant_login' not in client.get('/api/me/claims').text
    for path in [accounts, url]:
        assert client.get(path, params={'q': login_name}).status_code == 403
