"""Tests use a disposable MySQL database, never the development collection."""
import os
import uuid
from datetime import datetime, timezone, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update

from app import db
from app.collect import ensure_context, import_record
from app.main import app


@pytest.fixture(scope='session', autouse=True)
def isolated_mysql():
    original_url = db.database_url()
    password = os.getenv('AASP_LOCAL_ROOT_PASSWORD')
    if not password:
        pytest.fail('Tests require the isolated local MySQL from scripts/start-local.ps1')
    name = 'aasp_test_' + uuid.uuid4().hex
    test_url = original_url.set(username='root', password=password, database=name)
    db.engine.cache_clear()
    db.tables.cache_clear()
    os.environ['DATABASE_URL'] = test_url.render_as_string(hide_password=False)
    db.migrate()
    yield
    db.engine().dispose()
    db.engine.cache_clear()
    db.tables.cache_clear()
    admin = create_engine(test_url.set(database=''), isolation_level='AUTOCOMMIT')
    assert name.startswith('aasp_test_') and name.isidentifier()
    with admin.connect() as connection:
        connection.exec_driver_sql(f'DROP DATABASE `{name}`')
    admin.dispose()
    os.environ['DATABASE_URL'] = original_url.render_as_string(hide_password=False)


@pytest.fixture
def work():
    identity = uuid.uuid4().int % 10**15
    return {
        'id': f'https://openalex.org/W{identity}', 'title': f'AASP test {identity}',
        'type': 'article', 'publication_year': 2025, 'publication_date': '2025-01-01',
        'doi': None, 'primary_topic': {'id': 'https://openalex.org/T1', 'display_name': 'Test topic'},
        'open_access': {'is_oa': True}, 'primary_location': {},
        'authorships': [{'author': {'id': f'https://openalex.org/A{identity}', 'display_name': 'Fixture Researcher'}, 'institutions': []}],
    }


def ingest(work):
    from sqlalchemy import insert
    t = db.tables()
    with db.engine().begin() as connection:
        actor, source = ensure_context(connection, t)
        run = str(uuid.uuid4())
        task = connection.execute(insert(t['ingestion_task']).values(
            source_id=source, requested_by=actor, run_id=run, parameters={},
        )).inserted_primary_key[0]
        result = import_record(connection, t, work, task, run, source, actor)
    return result


def test_import_search_detail_portal(work):
    assert ingest(work) == 'published'
    with TestClient(app) as client:
        response = client.get('/api/achievements', params={'q': work['title']})
        assert response.status_code == 200
        data = response.json()
        assert data['total'] == 1
        assert isinstance(data['items'][0]['id'], str)
        detail = client.get('/api/achievements/' + data['items'][0]['id']).json()
        assert detail['type_details']['source_identifiers'] == [work['id']]
        assert detail['sources'][0]['url'] == work['id']
        assert datetime.fromisoformat(detail['updated_at']) <= datetime.now(timezone.utc) + timedelta(seconds=10)
        assert 'identity_evidence_key' not in str(detail)
        assert 'manual_protections' not in detail
        portal = client.get('/api/scholars/' + detail['authors'][0]['id'])
        assert portal.status_code == 200
        assert len(portal.json()['items']) == 1
        statistics = client.get('/api/statistics')
        assert statistics.status_code == 200
        assert statistics.json()['by_type']['paper'] >= 1


def test_repeat_and_changed_source_preserve_published_version(work):
    assert ingest(work) == 'published'
    assert ingest(work) == 'unchanged'
    old = work['title']
    work['title'] += ' changed'
    assert ingest(work) == 'review_required'
    with TestClient(app) as client:
        data = client.get('/api/achievements', params={'q': old}).json()
        assert data['total'] == 1
        assert data['items'][0]['title'] == old


def test_source_license_revocation_hides_list_detail_and_stats(work):
    assert ingest(work) == 'published'
    t = db.tables()
    with TestClient(app) as client:
        item = client.get('/api/achievements', params={'q': work['title']}).json()['items'][0]
        with db.engine().begin() as connection:
            connection.execute(update(t['data_source']).where(t['data_source'].c.name == 'OpenAlex').values(license_status='DENIED'))
        try:
            assert client.get('/api/achievements', params={'q': work['title']}).json()['total'] == 0
            assert client.get('/api/achievements/' + item['id']).status_code == 404
            assert client.get('/api/statistics').json()['total'] == 0
        finally:
            with db.engine().begin() as connection:
                connection.execute(update(t['data_source']).where(t['data_source'].c.name == 'OpenAlex').values(license_status='APPROVED'))


def test_invalid_record_remains_in_review(work):
    work['title'] = ''
    assert ingest(work) == 'review_required'
    t = db.tables()
    with db.engine().connect() as connection:
        assert connection.execute(select(t['etl_record_result'].c.issues).where(
            t['etl_record_result'].c.status == 'REVIEW_REQUIRED'
        )).first()


def test_pagination_and_filters_are_validated():
    with TestClient(app) as client:
        assert client.get('/api/achievements?page_size=101').status_code == 422
        assert client.get('/api/achievements?achievement_type=unknown').status_code == 422
        assert client.get('/api/achievements?year=100').status_code == 422
        assert client.get('/api/achievements', params={'q': "%' OR 1=1 --"}).json()['total'] == 0


def test_reapplying_migrations_is_safe():
    db.migrate()
    with TestClient(app) as client:
        assert client.get('/api/health').status_code == 200


def test_dblp_adapter_preserves_source_person_identity(monkeypatch):
    import httpx
    from app import collect as collector
    original_client = httpx.Client
    payload = {'result': {'hits': {'hit': [{'info': {
        'key': 'journals/example/Test2025', 'title': 'Fixture title', 'year': '2025',
        'type': 'Journal Articles', 'authors': {'author': {'@pid': '00/123', 'text': 'Fixture person'}},
    }}]}}}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    monkeypatch.setattr(collector.httpx, 'Client', lambda **kwargs: original_client(transport=transport))
    works = collector.fetch_dblp('fixture', 1)
    assert works[0]['type'] == 'article'
    assert works[0]['authorships'][0]['author']['id'] == 'https://dblp.org/pid/00/123'


def test_dblp_verification_html_is_not_imported(monkeypatch):
    import httpx
    from app import collect as collector
    original_client = httpx.Client
    transport = httpx.MockTransport(lambda request: httpx.Response(202, text='<html>verification</html>'))
    monkeypatch.setattr(collector.httpx, 'Client', lambda **kwargs: original_client(transport=transport))
    with pytest.raises(RuntimeError, match='interactive verification'):
        collector.fetch_dblp('fixture', 1)
