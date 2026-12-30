import json
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import delete, insert, select, update
from app import db, registry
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
        call = partial(send, admin, sid, root['id'])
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
    assert compare(base, dict(base, year=2024))[0] == pytest.approx(0.96, abs=1e-12)
    assert compare(base, dict(base, abstract=None))[0] == pytest.approx(0.90, abs=1e-12)
    assert compare(base, dict(base, year=2021, abstract=None, names=[]))[0] == pytest.approx(0.55, abs=1e-12)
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


def test_identities(admin, monkeypatch):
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
    original_audit = registry.audit

    def unavailable(connection, actor, entity, event, **details):
        if event == 'IDENTITY_AUTO':
            raise RuntimeError('模拟自动关联审计失败')
        original_audit(connection, actor, entity, event, **details)

    for i, action_name in enumerate(['SEPARATE', 'CONFIRMED', 'AUTO']):
        entry = dict(sample, title=['几何方法一', '代数方法二', '组合方法三'][i], number='P'+str(i),
                     external_id='P'+str(i), contributors=[person, dict(name='合作人乙')])
        result = send(admin, sid, fid, entry)
        assert result.status_code == 200, result.text
        key = result.json()[0]['achievement_id']
        if action_name == 'AUTO':
            automatic = admin.get(path+'?state=AUTO').json()[0]
            assert automatic['score'] == .9
            log = t['audit_log']
            with db.engine().connect() as conn:
                events = conn.execute(select(log).where(log.c.entity_type == 'catalog_identity',
                    log.c.entity_id == int(automatic['id']), log.c.action == 'IDENTITY_AUTO')).all()
            assert len(events) == 1 and events[0].actor_id
            assert person['orcid'] not in str(events[0].details)

            monkeypatch.setattr(registry, 'audit', unavailable)
            failed = dict(entry, title='回滚验证项目', external_id='R4', number='R4')
            with pytest.raises(RuntimeError, match='模拟自动关联审计失败'):
                send(admin, sid, fid, failed)
            with db.engine().connect() as conn:
                assert not conn.scalar(select(t['source_record'].c.id).where(t['source_record'].c.external_id == 'R4'))
                assert not conn.scalar(select(t['achievement'].c.id).where(t['achievement'].c.title == failed['title']))
            assert len(admin.get(path+'?state=AUTO').json()) == 1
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


@pytest.mark.parametrize('reverse', [False, True])
def test_ambiguous_authors_need_review(admin, reverse):
    fid = field(admin, '数学')['id']
    item = EXAMPLES[0]
    sid = source(item)
    person = dict(name='李明', orcid='0000-0002-1825-0097')
    people = [dict(person, orcid='0000-0001-5109-3700'), person]
    original, incoming = ([person], people) if not reverse else (people, [person])
    assert send(admin, sid, fid, dict(item, contributors=original)).json()[0]['status'] == 'published'
    other = dict(item, external_id='other', contributors=incoming)
    assert send(admin, sid, fid, other).json()[0]['status'] == 'review_required'


@pytest.mark.parametrize('change, expected', [('logout', 401), ('disabled', 401), ('demoted', 403)])
def test_catalog_revocation_after_authentication(admin, monkeypatch, change, expected):
    from fastapi import Depends
    from app import auth

    t = db.tables()
    def revoke(actor=Depends(auth.current_identity)):
        with db.engine().begin() as conn:
            if change == 'logout':
                conn.execute(delete(t['auth_session']).where(t['auth_session'].c.token_hash == actor.token_hash))
            else:
                values = dict(active=False) if change == 'disabled' else dict(role='USER')
                conn.execute(update(t['account']).where(t['account'].c.id == actor.id).values(**values))
        return actor

    monkeypatch.setitem(app.dependency_overrides, auth.require_csrf, revoke)
    response = admin.post(ROOT+'/fields', json=dict(code='revoked', name='撤权测试'))
    assert response.status_code == expected
    with db.engine().connect() as conn:
        assert not conn.scalar(select(t['research_field'].c.id).where(t['research_field'].c.code == 'revoked'))
        assert not conn.scalar(select(t['audit_log'].c.id).where(t['audit_log'].c.action == 'FIELD_EDIT'))


def test_import_orcid_chain(admin):
    fid = field(admin, '工程')['id']
    item = EXAMPLES[1]
    sid = source(item)
    person = dict(name='同一学者', institution='研究院', orcid='0000-0002-1825-0097')
    t = db.tables()
    with db.engine().begin() as conn:
        conn.execute(insert(t['institution']).values(name=person['institution']))

    def publish(number, title, author, partner):
        entry = dict(item, number=number, external_id=number, title=title,
                     contributors=[author, dict(name=partner)])
        response = send(admin, sid, fid, entry)
        assert response.status_code == 200, response.text
        assert response.json()[0]['status'] == 'published'
        detail = admin.get('/api/achievements/'+response.json()[0]['achievement_id']).json()
        assert person['orcid'] not in str(detail)
        return detail['authors'][0]['id']

    first = publish('A1', '空间研究', person, '合作甲')
    pending = publish('A2', '材料研究', person, '合作乙')
    assert pending != first
    assert admin.get(ROOT+'/identities').json()[0]['candidate'] == first
    assert publish('A3', '力学研究', person, '合作甲') == first
    assert admin.get(ROOT+'/identities?state=AUTO').json()[0]['candidate'] == first
    assert publish('A4', '光学研究', dict(person, name='冲突姓名', institution=None), '合作丙') != first
    with db.engine().connect() as conn:
        s = t['scholar']
        assert conn.scalars(select(s.c.id).where(s.c.orcid == person['orcid'])).all() == [int(first)]


def test_unreliable_orcid_kept_only_as_evidence(admin):
    fid = field(admin, '控制')['id']
    item = EXAMPLES[1]
    sid = source(item)
    repeated = '0000-0002-1825-0097'
    invalid = '0000-0002-1825-0098'
    authors = [dict(name=name, orcid=value) for name, value in
               [('甲', repeated), ('乙', repeated), ('丙', invalid)]]
    result = send(admin, sid, fid, dict(item, contributors=authors))
    assert result.status_code == 200, result.text
    s, rel = db.tables()['scholar'], db.tables()['achievement_scholar']
    with db.engine().connect() as conn:
        assert not conn.scalar(select(s.c.id).where(s.c.orcid.in_([repeated, invalid])))
        evidence = conn.scalars(select(rel.c.evidence_source).where(
            rel.c.achievement_id == result.json()[0]['achievement_id']).order_by(rel.c.author_order)).all()
        assert [e['orcid'] for e in evidence] == [repeated, repeated, invalid]

def test_public_examples_and_manual_policy(admin, client):
    config = ROOT + '/manual-sources'
    assert client.get(config).status_code == 401
    assert client.get(ROOT + '/operations').status_code == 401
    assert admin.get(ROOT + '/operations').json()['failure_rate'] is None
    fid = field(admin, 'SCI')['id']
    examples = json.loads((Path(__file__).parents[2]/'docs/examples/public-metadata.json').read_text('utf8'))
    examples.extend(item for item in EXAMPLES if item['kind'] in ('patent', 'award'))
    for item in examples:
        row = dict(name=urlsplit(item['url']).hostname, url=item['url'], mapping={'标题': 'title'},
                   interval_minutes=60, rate_limit=5, license_note='隔离环境手工核对样例')
        created = admin.post(config, json=row)
        assert created.status_code == 200, created.text
        sid = created.json()['id']
        assert admin.post(config, json=row).status_code == 409
        assert send(admin, sid, fid, item).status_code == 403
        data = dict(row, **created.json(), enabled=True, license_status='APPROVED')
        saved = admin.post(config, json=data)
        assert saved.status_code == 200
        assert admin.post(config, json=data).status_code == 409
        result = send(admin, sid, fid, item)
        assert result.status_code == 200, result.text
        key = result.json()[0]['achievement_id']
        assert send(admin, sid, fid, item).json()[0]['status'] == 'unchanged'
        details = client.get('/api/achievements/' + key).json()
        assert details['title'] == item['title'] and details['sources'][0]['url'] == item['url']
        assert client.get('/api/achievements', params={'q': item['title'], 'sort': 'relevance'}).json()['total'] == 1
    assert client.get('/api/statistics').json()['by_type'] == {x['kind']: 1 for x in examples}
    configs = admin.get(config).json()
    assert len(configs) == 4 and all(x['enabled'] is True for x in configs)
    assert admin.post(config, json=dict(configs[-1], license_status='DENIED')).status_code == 200
    assert client.get('/api/achievements/' + key).status_code == 404
    assert client.get('/api/achievements', params={'q': item['title'], 'sort': 'relevance'}).json()['total'] == 0
    assert client.get('/api/statistics').json()['total'] == 3
    history = admin.get(ROOT + '/statistics-history').json()
    assert [r['result']['total'] for r in history[:2]] == [3, 4]
    assert client.get(ROOT + '/statistics-history').status_code == 401
    assert admin.get(ROOT + '/operations').json()['finished'] == 8
    assert admin.post(config, json=dict(row, url='https://example.org/?key=abc')).status_code == 422
    assert admin.post(config, json=dict(row, mapping={'A': 'title', 'B': 'title'})).status_code == 422


def test_rank_and_excerpt(admin, client):
    fid = field(admin, 'RANK')['id']
    item = dict(kind='paper', title='Graph', venue='示例', year=2020, url='https://demo.example/p',
                external_id='exact', abstract='a'*300 + ' GRAPH ' + 'b'*300)
    sid = source(item)
    other = dict(item, title='A study of graph theory', year=2025, external_id='other')
    result = send(admin, sid, fid, other, item)
    assert result.status_code == 200, result.text
    def page(n, sort):
        return client.get('/api/achievements', params=dict(q='graph', page=n, page_size=1, sort=sort)).json()
    first = page(1, 'relevance')['items'][0]
    assert first['title'] == 'Graph' and 'GRAPH' in first['excerpt'] and len(first['excerpt']) < 160
    assert page(2, 'relevance')['items'][0]['title'] == other['title']
    assert page(1, 'newest')['items'][0]['title'] == other['title']
    assert page(3, 'relevance')['total'] == 2 and not page(3, 'relevance')['items']

def test_undo_automatic_link_and_reject(admin):
    fid = field(admin, 'UNDO')['id']
    item = dict(kind='paper', external_id='first', title='Safe matching', year=2020, venue='演示',
                contributors=[dict(name='Test Author')], number='10.1234/unique', url='https://demo.example/one')
    sid = source(item)
    original = send(admin, sid, fid, item).json()[0]
    second = send(admin, sid, fid, dict(item, external_id='second')).json()[0]
    assert second['status'] == 'linked'
    path = ROOT + '/works/' + original['achievement_id']
    current = admin.get(path).json()
    assert current['latest_review_id'] == second['review_id']
    undone = admin.post(path + '/undo-source', json=dict(version=current['version'],
                        review_id=second['review_id'], reason='重新核对公开来源'))
    assert undone.status_code == 200, undone.text
    assert admin.get(path).json()['latest_review_id'] is None
    assert action(admin, second['review_id'], decision='reject', version=undone.json()['review_version']).status_code == 200
