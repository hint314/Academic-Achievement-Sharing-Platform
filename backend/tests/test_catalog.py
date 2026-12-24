import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import insert, update
from app import db
from app.main import app
from app.matching import compare, decision
from app.identity_review import score_identity
from test_reviews import action, logged_client
from factories import create_account

ROOT = '/api/admin/catalog'
EXAMPLES = json.loads((Path(__file__).parents[2]/'docs/examples/catalog.json').read_text('utf8'))


@pytest.fixture
def admin(fresh_mysql):
    with logged_client(app, create_account(role='ADMIN')) as client:
        yield client


def field(client, name, **changes):
    data = dict(code=name, name=name, aliases=[name+'别名'])
    data.update(changes)
    result = client.post(ROOT+'/fields', json=data)
    assert result.status_code == 200, result.text
    return result.json()


def source(entry):
    with db.engine().begin() as conn:
        return conn.execute(insert(db.tables()['data_source']).values(name=urlsplit(entry['url']).hostname,
            entry_url=entry['url'], enabled=True, license_status='APPROVED',
            access_policy={'scope': 'isolated-fixture'})).inserted_primary_key[0]


def send(admin, sid, fid, *items):
    return admin.post(ROOT+'/import', json=dict(source_id=sid, field_id=fid, records=items))


def test_catalog(admin, client):
    assert client.get(ROOT+'/fields').status_code == 401
    root = field(admin, '工程')
    child = field(admin, '检索', parent_id=root['id'])
    assert client.get('/api/fields', params={'q':'检索别名'}).json()[0]['key'] == child['id']
    assert child in admin.get(ROOT+'/fields', params={'parent': root['id']}).json()
    assert root in admin.get(ROOT+'/fields', params={'q': '工程别名'}).json()
    edit = dict(id=root['id'], version=1, code='ENG', name='工程学', aliases=['工程'])
    assert admin.post(ROOT+'/fields', json=dict(edit, parent_id=child['id'])).status_code == 409
    assert admin.post(ROOT+'/fields', json=dict(edit, parent_id=99999)).status_code == 404
    assert admin.post(ROOT+'/fields', json=edit).json()['version'] == '2'
    assert admin.post(ROOT+'/fields', json=edit).status_code == 409
    history = admin.get(ROOT+'/fields/'+root['id']+'/history').json()
    assert history[0]['before'] == root and len(history) == 2
    for item in EXAMPLES:
        sid = source(item)
        call = lambda x: send(admin, sid, root['id'], x)
        assert call(dict(item, url='https://other.example/')).status_code == 422
        received = call(item)
        assert received.status_code == 200, received.text
        row = received.json()[0]
        assert row['status'] == 'published' and call(item).json()[0]['status'] == 'unchanged'
        assert call(dict(item, title='改写题名')).status_code == 409
        key = row['achievement_id']
        path = ROOT+'/works/'+key
        version = admin.get(path).json()['version']
        links = dict(version=version, field_ids=[child['id'], child['id']])
        assert admin.post(path, json=links).json()['field_ids'] == [child['id']]
        assert admin.post(path, json=links).status_code == 409
        detail = client.get('/api/achievements/'+key).json()
        assert detail['achievement_type'] == item['kind'] and detail['sources'][0]['url'] == item['url']
        assert detail['fields'] == ['工程学', '检索']
        params = dict(field_id=child['id'], achievement_type=item['kind'])
        assert client.get('/api/achievements', params=params).json()['total'] == 0
        assert client.get('/api/achievements', params=dict(params, include_secondary=True)).json()['total'] == 1
        with db.engine().begin() as conn:
            s = db.tables()['data_source']
            conn.execute(update(s).where(s.c.id == sid).values(license_status='DENIED'))
        assert call(item).status_code == 403
        assert client.get('/api/achievements/'+key).status_code == 404


def test_review(admin):
    assert [decision(x) for x in (.7499, .75, .8999, .90)] == ['independent','review','review','auto']
    base = dict(title='共享论文', names=['甲'], year=2025, venue='期刊', abstract='研究内容', key=None,
                orcids={'甲': 'a'}, institutions={'甲': 'a'})
    assert len(compare(base, dict(base, orcids={'甲':'b'}, institutions={'甲':'b'}))[1]) == 2
    assert compare(base, dict(base, year=2024))[0] == .96
    assert compare(base, dict(base, abstract=None))[0] == .90
    assert compare(base, dict(base, year=2021, abstract=None, names=[]))[0] == .55
    assert compare(dict(base, key='X'), dict(base, key='X', title='other title'))[1]
    fid = field(admin, '计算机')['id']
    item = EXAMPLES[2]
    sid = source(item)
    def run(**overrides):
        entry = dict(item, external_id=uuid4().hex)
        entry.update(overrides)
        return send(admin, sid, fid, entry).json()[0]
    paper = dict(kind='paper', title='Reliable retrieval', number='https://doi.org/10.1000/ABC',
                 contributors=[{'name':'A'}, {'name':'B'}])
    assert run(**paper)['status'] == 'published'
    assert run(**dict(paper, number='10.1000/abc', contributors=list(reversed(paper['contributors']))))['status'] == 'linked'
    foreign = run(**dict(paper, title='多语言题名'))
    assert foreign['status'] == 'review_required'
    assert action(admin, foreign['review_id'], decision='reject').status_code == 200
    first = run()
    assert run()['status'] == 'linked'
    conflict = run(contributors=[dict(name='Other')])
    assert conflict['status'] == 'review_required'
    assert action(admin, conflict['review_id'], decision='reject').status_code == 200
    mid = run(venue='另一机构')
    assert mid['status'] == 'review_required' and .75 <= mid['score'] < .9
    pending = admin.get('/api/admin/reviews?kind=CANDIDATE_DUPLICATE&status=REVIEW_REQUIRED&page_size=1').json()
    assert pending['total'] == 1 and pending['items'][0]['id'] == mid['review_id']
    assert action(admin, mid['review_id']).status_code == 200
    detail = admin.get('/api/achievements/'+first['achievement_id']).json()
    assert len(detail['sources']) == 3
    assert run(title='独立未关联成果')['status'] == 'published'


def test_identities(admin):
    person = dict(name='研究者甲', orcid='0000-0002-1825-0097', institution='机构甲')
    base = dict(orcid=person['orcid'], names={'甲'}, institution=1, coauthors={'乙'}, fields={1}, domain='example.org')
    assert score_identity(base, base) == (1, dict(orcid=1, institution=1, name=1, domain=1, coauthors=1, fields=1), False)
    assert score_identity(base, dict(base, orcid='other'))[2]
    assert score_identity(base, dict(base, institution=2, names={'乙'}))[2]
    fid = field(admin, '数学')['id']
    t = db.tables()
    with db.engine().begin() as conn:
        org = conn.execute(insert(t['institution']).values(name='机构甲')).inserted_primary_key[0]
        scholar = conn.execute(insert(t['scholar']).values(name=person['name'], orcid=person['orcid'],
                               institution_id=org)).inserted_primary_key[0]
        conn.execute(insert(t['scholar_portal']).values(scholar_id=scholar, public=True))
    sample = EXAMPLES[1]
    sid = source(sample)
    path = ROOT+'/identities'
    for i, action_name in enumerate(['SEPARATE', 'CONFIRMED', 'AUTO']):
        entry = dict(sample, title=['几何方法一', '代数方法二', '组合方法三'][i], number='P'+str(i),
                     external_id='P'+str(i), contributors=[person, dict(name='合作人乙')])
        result = send(admin, sid, fid, entry)
        assert result.status_code == 200, result.text
        key = result.json()[0]['achievement_id']
        if action_name == 'AUTO':
            assert admin.get(path+'?state=AUTO').json()[0]['score'] == .9
        else:
            pending = admin.get(path).json()[0]
            assert pending['score'] == .70
            url = path+'/'+pending['id']
            body = dict(action=action_name, reason='核实原始署名')
            assert admin.post(url, json=body).status_code == 200
            assert admin.post(url, json=body).status_code == 409
            assert admin.get(path+'?state='+action_name).json()[0]['reason'] == body['reason']
        detail = admin.get('/api/achievements/'+key).json()
        assert person['orcid'] not in str(detail)
        author = detail['authors'][0]
        assert (author['id'] == str(scholar)) == (action_name != 'SEPARATE')
