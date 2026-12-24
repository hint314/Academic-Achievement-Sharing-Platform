"""统计可选加速独立验收。默认无触发器路径见 test_statistics_v2。"""
import pytest
from sqlalchemy import delete, event, update

from app import db
from test_public_chain import ingest, work


@pytest.fixture
def stats_cache(fresh_mysql):
    with db.engine().begin() as conn:
        assert conn.engine.url.database.startswith('aasp_test_')
        for sql in (db.ROOT / 'enable_statistics_cache.sql').read_text(encoding='utf-8').split(';'):
            if sql.strip():
                conn.exec_driver_sql(sql)
    db.tables.cache_clear()


def read(client):
    response = client.get('/api/statistics')
    assert response.status_code == 200
    return response.json()


def test_hit_and_dimension_changes(stats_cache, client, work):
    assert ingest(work) == 'published'
    expected = read(client)
    assert expected['total'] == 1
    sql = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        sql.append(statement.upper())

    event.listen(db.engine(), 'before_cursor_execute', capture)
    try:
        assert read(client)['by_field'] == expected['by_field']
        assert not any('GROUP BY' in s or 'SHA2(' in s for s in sql)
    finally:
        event.remove(db.engine(), 'before_cursor_execute', capture)

    t = db.tables()
    with db.engine().begin() as conn:
        conn.execute(update(t['achievement']).values(year=None, achievement_type='patent'))
        conn.execute(update(t['research_field']).values(name='改名后', taxonomy_version='new'))
    changed = read(client)
    assert changed['by_field'][0]['label'] == '改名后'
    assert changed['by_year'] == []
    assert changed['by_type'] == {'patent': 1}
    with db.engine().begin() as conn:
        conn.execute(delete(t['achievement_source']))
    assert read(client)['total'] == 0


def test_uncommitted_and_revoked(stats_cache, client, work):
    assert ingest(work) == 'published'
    revoke = update(db.tables()['data_source']).values(license_status='DENIED')
    assert read(client)['total'] == 1
    with db.engine().connect() as writer:
        writer.execute(revoke)
        assert read(client)['total'] == 1
        writer.rollback()
    assert read(client)['total'] == 1
    with db.engine().begin() as writer:
        writer.execute(revoke)
    assert read(client)['total'] == 0


def test_missing_trigger_falls_back(stats_cache, client, work):
    assert ingest(work) == 'published'
    assert read(client)['total'] == 1
    with db.engine().begin() as conn:
        assert conn.engine.url.database.startswith('aasp_test_')
        conn.exec_driver_sql('DROP TRIGGER rev_data_source_update')
        conn.execute(update(db.tables()['data_source']).values(license_status='DENIED'))
    assert read(client)['total'] == 0
