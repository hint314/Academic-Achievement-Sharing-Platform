from copy import deepcopy
from uuid import uuid4

from sqlalchemy import delete, update

from app import db
from test_claims import approve, owner_fixture, portal, submit
from test_public_chain import ingest, work_fixture


def test_discovery(fresh_mysql, client, work):
    authors = work['authorships']
    authors[0]['institutions'] = [{'id': 'https://openalex.org/I1234', 'display_name': 'Local Lab',
                                    'type': 'education', 'country_code': 'CN'}]
    authors.append({'author': {'id': 'https://openalex.org/A222', 'display_name': 'Partner'}, 'institutions': []})
    assert ingest(work) == 'published'
    scholar = client.get('/api/scholars', params={'q': 'Fixture'}).json()['items'][0]
    path = '/api/scholars/' + scholar['id'] + '/network'
    assert client.get(path).json()['edges'] == []
    other = deepcopy(work)
    other.update(id=work['id']+'1', title='Another collaborative result')
    assert ingest(other) == 'published'
    filters = {'institution': 'Local Lab', 'source': 'OpenAlex'}
    assert client.get('/api/achievements', params=filters).json()['total'] == 2
    assert client.get('/api/achievements?source=unrelated').json()['total'] == 0
    data = client.get(path, params={'institution': 'Local Lab'}).json()
    assert data['sample_size'] == 2 and data['collaborators'] == 1
    assert data['synthetic_count'] == 2
    assert data['edges'][0]['count'] == 2
    extra = client.get('/api/scholars?q=Fixture&page=2').json()
    assert extra['items'] == [] and extra['total'] == 1
    assert client.get(path + '?field_id=999999').json()['edges'] == []
    assert client.get(path + '?institution=other').json()['edges'] == []
    with db.engine().begin() as connection:
        connection.execute(update(db.tables()['data_source']).values(license_status='PENDING'))
    assert client.get(path).json()['sample_size'] == 0
    assert client.get('/api/scholars?q=Fixture').json()['total'] == 0


def test_requests(owner, admin_client, work):
    client, _ = owner
    person = portal()
    approve(admin_client, submit(client, person))
    assert ingest(work) == 'published'
    target = client.get('/api/achievements', params={'q': work['title']}).json()['items'][0]['id']
    path = '/api/me/portals/' + person['portal_id'] + '/requests'
    public = '/api/scholars/' + person['scholar_id']
    payload = dict(kind='ADD', achievement_id=target, evidence='Publication reference', request_key=uuid4().hex)
    decision = dict(approve=True, reason='Checked')
    assert client.post('/api/me/portals/' + portal()['portal_id'] + '/requests', json=payload).status_code == 403
    for kind, status in [('ADD', 'APPROVED'), ('REMOVE', 'APPROVED'), ('NEW', 'ACCEPTED'), ('CORRECT', 'REJECTED')]:
        payload.update(kind=kind, request_key=uuid4().hex, achievement_id=None if kind == 'NEW' else target)
        response = client.post(path, json=payload)
        assert response.status_code == 200, response.text
        item = response.json()
        assert client.post(path, json=payload).json() == item
        assert client.post(path, json=dict(payload, request_key=uuid4().hex)).status_code == 409
        if kind != 'NEW':
            changed = dict(payload, evidence='另一份补充说明', request_key=uuid4().hex)
            assert client.post(path, json=changed).status_code == 409
        review = '/api/admin/portal-requests/' + item['id']
        assert client.post(review, json=decision).status_code == 403
        assert item in admin_client.get('/api/me/portal-requests').json()['items']
        if kind == 'CORRECT':
            grant = db.tables()['portal_authorization']
            with db.engine().begin() as connection:
                connection.execute(delete(grant).where(grant.c.portal_id == person['portal_id']))
            assert admin_client.post(review, json=decision).status_code == 409
            decision['approve'] = False
        result = admin_client.post(review, json=decision)
        assert result.json()['status'] == status, result.text
        assert admin_client.post(review, json=decision).status_code == 409
        data = client.get(public).json()
        assert [x['id'] for x in data['items']] == ([target] if kind == 'ADD' else [])
        assert payload['evidence'] not in str(data)
    assert client.get('/api/me/portal-requests').json()['total'] == 4
