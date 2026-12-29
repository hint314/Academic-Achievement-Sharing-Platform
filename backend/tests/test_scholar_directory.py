"""学者目录在真实表结构上验证同名消歧及公开边界。"""
from copy import deepcopy

from sqlalchemy import update

from app import db
from test_discovery_refresh import cached
from test_public_chain import ingest, work_fixture


def test_cached_directory(cached, client):
    result = client.get('/api/scholars', params={'institution': 'Test', 'field': 'topic'}).json()
    assert result['total'] == 1
    person = result['items'][0]
    assert person['institutions'] == ['Test Lab']
    assert person['fields'] == ['Test topic']
    assert not person['work']['synthetic']
    assert client.get('/api/scholars', params={'field': '%'}).json()['total'] == 0
    with db.engine().begin() as conn:
        conn.execute(update(cached['data_source']).values(license_status='DENIED'))
    assert not client.get('/api/scholars', params={'institution': 'Test'}).json()['items']


def test_same_names_across_pages(fresh_mysql, client, work):
    for index in range(12):
        paper = deepcopy(work)
        paper.update(id=f'https://openalex.org/W{10000+index}', title=f'Directory paper {index}')
        author = paper['authorships'][0]
        author['author']['id'] = f'https://openalex.org/A{10100+index}'
        if index == 11:
            author['institutions'] = [
                dict(id=f'https://openalex.org/I{i}', display_name=name, type='education', country_code='CN')
                for i, name in [(23, 'West campus'), (24, 'South campus')]]
            paper['primary_topic'] = dict(id='https://openalex.org/T55', display_name='Ecology')
            paper['authorships'].append(dict(author=dict(id='https://openalex.org/A20000', display_name='Coauthor'),
                                              institutions=[]))
        assert ingest(paper) == 'published'
    def lookup(**params):
        return client.get('/api/scholars', params=params).json()
    assert client.get('/api/scholars?q=%20').status_code == 422
    assert lookup(q='Fixture')['total'] == 12
    assert len(lookup(q='Fixture', page=2)['items']) == 2
    assert lookup(q='Coauthor', institution='campus')['total'] == 0
    assert lookup(q='Coauthor')['items'][0]['institutions'] == []
    assert lookup(institution='West', field='Test')['total'] == 0
    hit = lookup(q='Fixture', institution='South', field='Eco')
    assert hit['total'] == 1
    beyond = lookup(institution='South', field='Eco', page=2)
    assert beyond['total'] == 1 and beyond['items'] == []
    person = hit['items'][0]
    assert person['institutions'] == ['South campus', 'West campus']
    assert person['work']['title'] == 'Directory paper 11'
    assert person['work']['synthetic']
    assert lookup(field='Ecology')['total'] == 2
    assert lookup(institution='campus')['total'] == 1
    with db.engine().begin() as conn:
        conn.execute(update(db.tables()['institution']).values(active=False))
    assert lookup(institution='campus')['total'] == 0
    assert lookup(q='Fixture', field='Eco')['items'][0]['institutions'] == []


def test_removed_paper_is_not_recommended(fresh_mysql, client, work):
    from sqlalchemy import insert, select
    from factories import create_account
    assert ingest(work) == 'published'
    t = db.tables()
    account = create_account()
    with db.engine().begin() as conn:
        conn.execute(insert(t['portal_request']).values(
            portal_id=conn.scalar(select(t['scholar_portal'].c.id)),
            achievement_id=conn.scalar(select(t['achievement'].c.id)), target_version=1,
            applicant_id=account['id'], kind='REMOVE', status='APPROVED',
            evidence='测试门户隐藏作品', request_key='remove_sample'))
    hit = client.get('/api/scholars?q=Fixture').json()['items'][0]
    assert hit['work'] is None and hit['fields'] == []
    assert client.get('/api/scholars?field=topic').json()['total'] == 0
