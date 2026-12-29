"""独立 MySQL 库核对只读检索快照及失效行为。"""
import pytest
from sqlalchemy import delete, select, update

from app import db
from app.search import snapshot_available
from app.search_delta import drain_batch
from test_public_chain import ingest, work_fixture


def apply(name):
    with db.engine().connect() as conn:
        assert conn.engine.url.database.startswith('aasp_test_')
        for statement in (db.ROOT / name).read_text(encoding='utf8').split(';'):
            if statement.strip():
                conn.exec_driver_sql(statement)
        conn.commit()
    db.tables.cache_clear()


def ready():
    with db.engine().connect().execution_options(isolation_level='REPEATABLE READ') as conn:
        return snapshot_available(conn, db.tables())


@pytest.fixture
def indexed(fresh_mysql, work):
    work['title'] = 'Alpha 100%_AB / testing'
    work['authorships'][0]['author']['display_name'] = 'First Name'
    assert ingest(work) == 'published'
    apply('enable_search.sql')
    assert not ready()
    apply('refresh_search.sql')
    assert ready()
    return db.tables()


def test_equivalent_results(fresh_mysql, client, work):
    for i, title in enumerate(('Alpha 100%_AB / testing', 'Café 中文', 'ALPHA second')):
        row = dict(work, id=work['id'] + str(i), title=title)
        row['authorships'] = [
            {'author': {'id': work['id'] + f'/p{j}', 'display_name': name}, 'institutions': []}
            for j, name in enumerate(('First Name', 'Second Name'))
        ]
        assert ingest(row) == 'published'
    cases = [{'q': q} for q in ('', 'aLpHa', '中文', 'cafe', 'café', 'Álpha', '100%_', '/', 'name',
                                 'first', 'name\nSecond', 'testingFirst', 'NameSecond', 'not-found')]
    cases.extend([{'q': 'name', 'page': p, 'page_size': 1, 'sort': 'oldest'} for p in (1, 2, 4)])
    cases.extend([{'q': 'name', 'year': 2025}, {'source': 'OpenAlex'}, {'year': 2016}])

    cases.extend([dict(params, sort='relevance') for params in cases if params.get('q')])

    def pages():
        result = []
        for params in cases:
            response = client.get('/api/achievements', params=params)
            assert response.status_code == 200
            result.append(response.json())
        return result

    expected = pages()
    apply('enable_search.sql')
    apply('refresh_search.sql')
    assert ready() and pages() == expected


def test_long_authorship_keeps_last_name(indexed, work, client):
    item = dict(work, id=work['id'] + '91', title='Extended contributor list')
    item['authorships'] = [
        {'author': {'id': f'https://openalex.org/A{9300000+i}',
                    'display_name': 'Contributor ' + str(i) + 'x' * 55}, 'institutions': []}
        for i in range(20)
    ]
    item['authorships'][-1]['author']['display_name'] = 'Tail Author'
    assert ingest(item) == 'published' and ready()
    with db.engine().connect() as conn:
        assert conn.exec_driver_sql('SELECT COUNT(*) FROM search_page WHERE short_terms IS NULL').scalar() == 1
    assert client.get('/api/achievements', params={'q': 'Tail Author'}).json()['total'] == 1


def test_rename_and_rollback(indexed, client):
    scholar = indexed['scholar']
    with db.engine().connect().execution_options(isolation_level='REPEATABLE READ') as conn:
        assert snapshot_available(conn, indexed)
        conn.execute(update(scholar).values(name='After Rename'))
        assert not snapshot_available(conn, indexed)
        conn.rollback()
    assert ready()
    with db.engine().begin() as conn:
        conn.execute(update(scholar).values(name='After Rename'))
    assert not ready()
    assert client.get('/api/achievements?q=Rename').json()['total'] == 1
    assert client.get('/api/achievements?q=First').json()['total'] == 0
    assert drain_batch(db.engine(), indexed) == 1
    assert ready() and client.get('/api/achievements?q=Rename').json()['total'] == 1


def test_revocation(indexed, client):
    with db.engine().begin() as conn:
        conn.execute(update(indexed['data_source']).values(license_status='DENIED'))
    assert not ready()
    for query in ('', 'Alpha', 'First'):
        assert client.get('/api/achievements', params={'q': query}).json()['total'] == 0
        assert client.get('/api/achievements', params={'q': query, 'sort': 'relevance'}).json()['total'] == 0


def test_unlink(indexed, client):
    with db.engine().begin() as conn:
        conn.execute(delete(indexed['achievement_scholar']))
    assert not ready()
    assert client.get('/api/achievements?q=First').json()['total'] == 0
    assert drain_batch(db.engine(), indexed) == 1 and ready()
    assert client.get('/api/achievements?q=First').json()['total'] == 0


def test_missing_guard(indexed, client):
    with db.engine().begin() as conn:
        assert conn.engine.url.database.startswith('aasp_test_')
        conn.exec_driver_sql('DROP TRIGGER invalidate_achievement_update')
        conn.execute(update(indexed['achievement']).values(publication_status='WITHDRAWN'))
        assert conn.scalar(select(indexed['search_epoch'].c.ready))
    assert not ready()
    assert client.get('/api/achievements').json()['total'] == 0


def test_import_is_atomic_and_repeatable(indexed, client, work):
    new = dict(work, id=work['id'] + '7', title='Incoming Delta')
    assert ingest(new) == 'published'
    assert ready()
    assert ingest(new) == 'unchanged'
    assert ready() and drain_batch(db.engine(), indexed) == 0
    assert client.get('/api/achievements?q=Incoming').json()['total'] == 1
    assert client.get('/api/achievements?q=First').json()['total'] == 2


def test_bounded_queue_withdraw_and_republish(indexed, client, work):
    assert ingest(dict(work, id=work['id'] + '3', title='Second')) == 'published'
    a = indexed['achievement']
    with db.engine().begin() as conn:
        conn.execute(update(a).values(publication_status='WITHDRAWN'))
        conn.execute(update(a).values(title='New Title'))
    assert not ready()
    assert drain_batch(db.engine(), indexed, 1) == 1 and not ready()
    assert drain_batch(db.engine(), indexed, 1) == 1 and ready()
    assert client.get('/api/achievements').json()['total'] == 0
    with db.engine().begin() as conn:
        conn.execute(update(a).values(publication_status='PUBLISHED'))
    assert drain_batch(db.engine(), indexed) == 2 and ready()
    assert client.get('/api/achievements?q=New').json()['total'] == 2


def test_skip_locked_and_retry(indexed):
    with db.engine().begin() as conn:
        conn.execute(update(indexed['achievement']).values(title='Pending'))
    with db.engine().begin() as locker:
        locker.execute(select(indexed['search_dirty']).with_for_update()).all()
        assert drain_batch(db.engine(), indexed) == 0 and not ready()
    assert drain_batch(db.engine(), indexed) == 1 and ready()


def test_failed_projection_rolls_back_import(indexed, work):
    from sqlalchemy import event

    def fail(conn, cursor, statement, parameters, context, executemany):
        if 'INSERT INTO search_page' in statement:
            raise RuntimeError('模拟索引失败')

    event.listen(db.engine(), 'before_cursor_execute', fail)
    new = dict(work, id=work['id'] + '8', title='Retry Delta')
    try:
        with pytest.raises(RuntimeError, match='模拟索引失败'):
            ingest(new)
    finally:
        event.remove(db.engine(), 'before_cursor_execute', fail)
    assert ready() and ingest(new) == 'published' and ready()

def test_delta_cli_rejects_unrelated_database(monkeypatch):
    import runpy
    from sqlalchemy.engine import make_url
    monkeypatch.setattr(db, 'database_url', lambda: make_url('mysql+pymysql://127.0.0.1:1/unrelated'))
    import sys
    monkeypatch.delitem(sys.modules, 'app.search_delta', raising=False)
    with pytest.raises(SystemExit, match='只允许直连本机'):
        runpy.run_module('app.search_delta', run_name='__main__')


def test_delta_invalid_limits_and_retry(indexed):
    for limit in (0, 501):
        with pytest.raises(ValueError):
            drain_batch(db.engine(), indexed, limit)
    assert drain_batch(db.engine(), indexed, 500) == 0

def test_delta_warning_preserves_queue_and_old_index(indexed):
    from sqlalchemy import event

    with db.engine().begin() as conn:
        original = conn.scalar(select(indexed['search_page'].c.terms))
        conn.execute(update(indexed['achievement']).values(title='Updated field'))
    def warning(conn, cursor, statement, parameters, context, executemany):
        if statement == 'SELECT @@warning_count':
            return 'SELECT 1', parameters
        return statement, parameters

    engine = db.engine()
    event.listen(engine, 'before_cursor_execute', warning, retval=True)
    try:
        with pytest.raises(RuntimeError, match='增量检索出现数据库警告'):
            drain_batch(engine, indexed)
    finally:
        event.remove(engine, 'before_cursor_execute', warning)
    with engine.connect() as conn:
        assert conn.scalar(select(indexed['search_page'].c.terms)) == original
        assert conn.scalar(select(indexed['search_dirty'].c.id)) is not None
    assert not ready()
    assert drain_batch(engine, indexed) == 1 and ready()
