"""独立测试库核对快照结果和授权变更。"""
import pytest
from sqlalchemy import update

from app import db
from app.discovery_refresh import refresh
from app.statistics import discovery_current
from test_public_chain import ingest, work_fixture
from test_search_snapshot import apply


def current():
    with db.engine().connect().execution_options(isolation_level='REPEATABLE READ') as conn:
        return discovery_current(conn, db.tables())


def results(client):
    people = client.get('/api/scholars?q=Fixture').json()
    rank = client.get('/api/statistics/institutions').json()
    rank.pop('generated_at')
    return people, rank


@pytest.fixture
def cached(fresh_mysql, client, work):
    work['authorships'][0]['institutions'] = [
        dict(id='https://openalex.org/I123', display_name='Test Lab', type='education', country_code='CN')]
    assert ingest(work) == 'published'
    with db.engine().begin() as conn:
        conn.execute(update(db.tables()['achievement']).values(synthetic=False))
    expected = results(client)
    assert expected[0]['total'] == expected[1]['sample_size'] == 1
    apply('enable_statistics_cache.sql')
    apply('enable_discovery.sql')
    assert not current()
    with db.engine().execution_options(isolation_level='REPEATABLE READ').begin() as conn:
        refresh(conn, db.tables())
    assert current()
    assert results(client) == expected
    return db.tables()


def test_read_committed_guard(cached, client):
    with db.engine().connect().execution_options(isolation_level='READ COMMITTED') as conn:
        assert not discovery_current(conn, cached)
        with pytest.raises(RuntimeError, match='可重复读'):
            refresh(conn, cached)
    assert current()
    assert results(client)[0]['total'] == 1


def test_revocation(cached, client):
    assert client.get('/api/scholars?q=Fixture&page=2').json()['total'] == 1
    assert client.get('/api/scholars?q=%25').json()['total'] == 0
    revoke = update(cached['data_source']).values(license_status='DENIED')
    with db.engine().connect() as conn:
        conn.execute(revoke)
        assert current()
        conn.rollback()
    assert current()
    with db.engine().begin() as conn:
        conn.execute(revoke)
    assert not current()
    people, rank = results(client)
    assert people['items'] == rank['items'] == []


def test_portal_and_org(cached, client):
    with db.engine().begin() as conn:
        conn.execute(update(cached['scholar_portal']).values(public=False))
    assert not current()
    assert results(client)[0]['total'] == 0
    with db.engine().execution_options(isolation_level='REPEATABLE READ').begin() as conn:
        refresh(conn, cached)
    assert current()
    with db.engine().begin() as conn:
        conn.execute(update(cached['institution']).values(active=False))
    assert not current()
    assert results(client)[1]['sample_size'] == 0


def test_guard_removed(cached, client):
    with db.engine().begin() as conn:
        assert conn.engine.url.database.startswith('aasp_test_')
        conn.exec_driver_sql('DROP TRIGGER rev_scholar_update')
        conn.execute(update(cached['scholar']).values(name='Renamed'))
    assert not current()
    assert results(client)[0]['total'] == 0


def test_new_day_and_invalidation(cached, client):
    def overview():
        report = client.get('/api/statistics').json()
        report.pop('generated_at')
        return report

    report = overview()
    assert report['total'] == 1
    with db.engine().begin() as conn:
        conn.execute(cached['statistics_snapshot'].delete())
    assert overview() == report
    with db.engine().begin() as conn:
        conn.execute(update(cached['achievement']).values(year=2023))
    assert not current()
    assert overview()['by_year'] == [{'year': 2023, 'count': 1}]
    with db.engine().begin() as conn:
        conn.execute(update(cached['data_source']).values(license_status='DENIED'))
    assert overview()['total'] == 0


def test_mixed_licenses_tied_rank(fresh_mysql, client, work):
    work['authorships'][0]['institutions'] = [
        dict(id=f'https://openalex.org/I{i}', display_name=f'Lab {i}', type='education', country_code='CN')
        for i in range(1, 23)]
    assert ingest(work) == 'published'
    t = db.tables()
    with db.engine().begin() as conn:
        conn.execute(update(t['achievement']).values(synthetic=False))
        conn.execute(t['data_source'].insert().values(name='Other', license_status='DENIED', access_policy={}))
    expected = results(client)
    rank = expected[1]
    assert rank['sample_size'] == 1
    assert len(rank['items']) == 20
    assert all(item['count'] == item['rank'] == 1 for item in rank['items'])
    ids = [int(item['id']) for item in rank['items']]
    assert ids == sorted(set(ids))
    apply('enable_statistics_cache.sql')
    apply('enable_discovery.sql')
    with db.engine().execution_options(isolation_level='REPEATABLE READ').begin() as conn:
        refresh(conn, db.tables())
    assert current()
    assert results(client) == expected


def test_type_page_counts_and_fallback(cached, client):
    def page(kind='paper', **filters):
        response = client.get('/api/achievements', params=dict(achievement_type=kind, **filters))
        assert response.status_code == 200
        data = response.json()
        return data['total'], len(data['items'])

    assert page() == (1, 1)
    assert page(page=2) == (1, 0)
    assert page('award') == (0, 0)
    for filters in (dict(year=1900), dict(q='absent-keyword'), dict(source='absent-source'),
                    dict(institution='absent-org'), dict(field_id=999999),
                    dict(field_id=999999, include_secondary=True)):
        assert page(**filters) == (0, 0)
    with db.engine().begin() as conn:
        conn.execute(update(cached['data_source']).values(license_status='DENIED'))
    assert not current()
    assert page() == (0, 0)
