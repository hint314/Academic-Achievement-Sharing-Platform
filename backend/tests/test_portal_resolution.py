from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import Depends
from app import auth
from test_reviews import logged_client

from sqlalchemy import delete, insert, select, update
from fastapi.testclient import TestClient
from app import db
from app.main import app
from factories import WEB, create_account, login
from test_claims import approve, owner_fixture, portal, submit
from test_public_chain import ingest, work_fixture


def accepted(client, admin, person, kind, target=None):
    path = '/api/me/portals/' + person['portal_id'] + '/requests'
    payload = dict(kind=kind, achievement_id=target, evidence=uuid4().hex, request_key=uuid4().hex)
    row = client.post(path, json=payload).json()
    review = '/api/admin/portal-requests/' + row['id']
    result = admin.post(review, json=dict(approve=True, reason='已核对线索'))
    assert result.json()['status'] == 'ACCEPTED', result.text
    assert result.json() in admin.get('/api/me/portal-requests?stage=ACCEPTED').json()['items']
    assert client.post(path, json=dict(payload, request_key=uuid4().hex)).status_code == 409
    return review + '/resolve'


def test_correction_and_import(owner, admin_client, work):
    client, _ = owner
    person = portal()
    approve(admin_client, submit(client, person))
    t = db.tables()
    scholar = t['scholar']
    assert ingest(work) == 'published'
    target = client.get('/api/achievements', params={'q': work['title']}).json()['items'][0]['id']
    public = '/api/achievements/' + target
    before = client.get(public).json()
    previous = before['authors'][0]['id']
    path = accepted(client, admin_client, person, 'CORRECT', target)
    new_path = accepted(client, admin_client, person, 'NEW')
    payload = dict(confirm=True, reason='已核对来源与署名', achievement_id=target, expected_version=before['version'])
    assert admin_client.post(new_path, json=payload).status_code == 409
    payload['previous_scholar_id'] = previous
    assert client.post(path, json=payload).status_code == 403
    with TestClient(app, headers=WEB) as other:
        login(other, create_account(role='SCHOLAR'))
        assert other.get('/api/me/portal-requests?stage=ACCEPTED').json()['items'] == []
    assert admin_client.post(path, json=payload).status_code == 409
    with db.engine().begin() as conn:
        conn.execute(update(scholar).where(scholar.c.id == person['scholar_id']).values(name=before['authors'][0]['name']))
        conn.execute(update(scholar).where(scholar.c.id == previous).values(orcid='0000-0002-1825-0097'))
    assert admin_client.post(path, json=payload).status_code == 409
    with db.engine().begin() as conn:
        conn.execute(update(scholar).where(scholar.c.id == previous).values(orcid=None))
    assert admin_client.post(path, json=dict(payload, expected_version=900)).status_code == 409
    a = t['achievement']
    with db.engine().begin() as conn:
        conn.execute(update(a).where(a.c.id == target).values(manual_protections=['authors']))
    assert admin_client.post(path, json=payload).status_code == 409
    with db.engine().begin() as conn:
        conn.execute(update(a).where(a.c.id == target).values(manual_protections=None))
    unchanged = client.get(public).json()
    assert unchanged['authors'] == before['authors'] and unchanged['version'] == before['version']
    result = admin_client.post(path, json=payload)
    assert result.json()['status'] == 'RESOLVED', result.text
    assert admin_client.post(path, json=payload).status_code == 409
    after = client.get(public).json()
    assert after['authors'][0]['id'] == person['scholar_id']
    assert int(after['version']) == int(before['version']) + 1
    assert payload['reason'] not in str(after)
    with db.engine().connect() as conn:
        log = t['update_record']
        change = conn.execute(select(log).where(log.c.target_id == target,
                              log.c.rule_version == 'portal-correction-v1')).one()
        assert (change.old_value, change.new_value) == (previous, person['scholar_id'])
    payload.pop('previous_scholar_id')
    payload['expected_version'] = after['version']
    result = admin_client.post(new_path, json=payload).json()
    assert result['resolved_achievement_id'] == target
    assert result in admin_client.get('/api/me/portal-requests?stage=FINISHED').json()['items']
    assert result in client.get('/api/me/portal-requests').json()['items']
    assert client.get(public).json() == after


def test_revoked_can_only_close(owner, admin_client):
    client, _ = owner
    person = portal()
    approve(admin_client, submit(client, person))
    path = accepted(client, admin_client, person, 'NEW')
    grant = db.tables()['portal_authorization']
    with db.engine().begin() as conn:
        conn.execute(delete(grant).where(grant.c.portal_id == person['portal_id']))
    assert admin_client.post(path, json=dict(confirm=True, reason='尝试办结')).status_code == 409
    result = admin_client.post(path, json=dict(confirm=False, reason='授权已撤回')).json()
    assert result['status'] == 'CLOSED' and not result['resolved_achievement_id']
    assert result in client.get('/api/me/portal-requests').json()['items']


def test_superseded_display_request(owner, admin_client, work):
    client, _ = owner
    person = portal()
    approve(admin_client, submit(client, person))
    assert ingest(work) == 'published'
    target = client.get('/api/achievements', params={'q': work['title']}).json()['items'][0]['id']

    def propose(kind):
        response = client.post('/api/me/portals/' + person['portal_id'] + '/requests', json=dict(
            kind=kind, achievement_id=target, evidence=uuid4().hex, request_key=uuid4().hex))
        assert response.status_code == 200
        return '/api/admin/portal-requests/' + response.json()['id']

    decision = dict(approve=True, reason='已核实申请')
    # 模拟防重上线前已经存在的旧单，当前接口不再允许同时提交两个 ADD。
    r = db.tables()['portal_request']
    with db.engine().begin() as conn:
        grant = db.tables()['portal_authorization']
        applicant = conn.scalar(select(grant.c.account_id).where(grant.c.portal_id == person['portal_id']))
        old_id = conn.execute(insert(r).values(portal_id=person['portal_id'], applicant_id=applicant,
            achievement_id=target, target_version=1, kind='ADD', evidence='历史申请',
            request_key=uuid4().hex, status='REJECTED')).inserted_primary_key[0]
    older = '/api/admin/portal-requests/' + str(old_id)
    assert admin_client.post(propose('ADD'), json=decision).status_code == 200
    assert admin_client.post(propose('REMOVE'), json=decision).status_code == 200
    with db.engine().begin() as conn:
        conn.execute(update(r).where(r.c.id == old_id).values(status='PENDING'))
    result = admin_client.post(older, json=decision)
    assert result.status_code == 409 and '更新的展示决定' in result.text
    assert client.get('/api/scholars/' + person['scholar_id']).json()['items'] == []
    rejected = admin_client.post(older, json=dict(approve=False, reason='已被后续申请替代'))
    assert rejected.json()['status'] == 'REJECTED'


def test_conflicting_institutions_with_unknown_applicant(owner, admin_client, work):
    client, _ = owner
    person = portal()
    approve(admin_client, submit(client, person))
    assert ingest(work) == 'published'
    target = client.get('/api/achievements', params={'q': work['title']}).json()['items'][0]['id']
    public = '/api/achievements/' + target
    before = client.get(public).json()
    author = before['authors'][0]
    path = accepted(client, admin_client, person, 'CORRECT', target)
    t = db.tables()
    s, rel = t['scholar'], t['achievement_scholar']
    with db.engine().begin() as conn:
        orgs = [conn.execute(t['institution'].insert().values(name=name)).inserted_primary_key[0]
                for name in ('原学者所在机构', '署名所在机构')]
        conn.execute(update(s).where(s.c.id == person['scholar_id']).values(name=author['name']))
        conn.execute(update(s).where(s.c.id == author['id']).values(institution_id=orgs[0]))
        conn.execute(update(rel).where(rel.c.achievement_id == target).values(institution_id=orgs[1]))
    result = admin_client.post(path, json=dict(confirm=True, reason='核对原始署名',
        achievement_id=target, previous_scholar_id=author['id'], expected_version=before['version']))
    assert result.status_code == 409
    after = client.get(public).json()
    assert after['version'] == before['version'] and after['authors'][0]['id'] == author['id']


@pytest.mark.parametrize('stage, change, code', [
    ('edit', 'demoted', 403), ('propose', 'logout', 401), ('review', 'disabled', 401), ('resolve', 'demoted', 403)])
def test_revoked_during_request(owner, admin_client, monkeypatch, stage, change, code):
    client, _ = owner
    person = portal()
    approve(admin_client, submit(client, person))
    path = '/api/me/portals/' + person['portal_id'] + '/requests'
    data = dict(kind='NEW', request_key=uuid4().hex, evidence='撤权验证材料')
    t = db.tables()
    r = t['portal_request']
    if stage in ('review', 'resolve'):
        key = client.post(path, json=data).json()['id']
        path = '/api/admin/portal-requests/' + key
        data = dict(approve=True, reason='已核对')
        if stage == 'resolve':
            assert admin_client.post(path, json=data).status_code == 200
            path += '/resolve'
            data = dict(confirm=False, reason='不通过')

    def revoke(actor=Depends(auth.current_identity)):
        with db.engine().begin() as conn:
            if change == 'logout':
                conn.execute(delete(t['auth_session']).where(t['auth_session'].c.token_hash == actor.token_hash))
            else:
                changes = dict(active=False) if change == 'disabled' else dict(role='USER')
                conn.execute(update(t['account']).where(t['account'].c.id == actor.id).values(**changes))
        return actor

    with logged_client(app, create_account(role='ADMIN')) as reviewer:
        monkeypatch.setitem(app.dependency_overrides, auth.require_csrf, revoke)
        if stage == 'edit':
            response = client.patch(path.removesuffix('/requests'), json=dict(
                expected_version='1', public=True, public_bio='越权写入', research_interests=[]))
        else:
            response = (client if stage == 'propose' else reviewer).post(path, json=data)
        assert response.status_code == code
    with db.engine().connect() as conn:
        assert conn.scalar(select(r.c.status).where(r.c.portal_id == person['portal_id'])) == {
            'edit': None, 'propose': None, 'review': 'PENDING', 'resolve': 'ACCEPTED'}[stage]
        if stage == 'edit':
            p = t['scholar_portal']
            assert conn.scalar(select(p.c.version).where(p.c.id == person['portal_id'])) == 1
        if stage == 'resolve':
            done = t['portal_resolution']
            assert not conn.scalar(select(done.c.request_id).where(done.c.request_id == key))


def test_concurrent_proposals(owner, admin_client, work):
    client, _ = owner
    person = portal()
    approve(admin_client, submit(client, person))
    assert ingest(work) == 'published'
    target = client.get('/api/achievements', params={'q': work['title']}).json()['items'][0]['id']
    path = '/api/me/portals/' + person['portal_id'] + '/requests'

    def race(same_key):
        barrier = Barrier(2)
        shared = uuid4().hex

        def send(index):
            body = dict(kind='CORRECT' if same_key else 'ADD', achievement_id=target,
                        request_key=shared if same_key else uuid4().hex,
                        evidence='并发核验材料' + ('' if same_key else str(index)))
            barrier.wait(timeout=10)
            return client.post(path, json=body)

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(send, range(2)))

    assert sorted(r.status_code for r in race(False)) == [200, 409]
    a, b = race(True)
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
    assert client.get('/api/me/portal-requests').json()['total'] == 2
    for evidence in ['新成果甲材料', '新成果乙材料']:
        assert client.post(path, json=dict(kind='NEW', evidence=evidence, request_key=uuid4().hex)).status_code == 200
    assert client.get('/api/me/portal-requests').json()['total'] == 4
