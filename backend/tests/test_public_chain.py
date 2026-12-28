"""Tests use a disposable MySQL database, never the development collection."""
import json
import uuid
from pathlib import Path
from datetime import datetime, timezone, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import db
from app.collect import ensure_context, import_record
from app.main import app


@pytest.fixture(name='work')
def work_fixture():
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
        result = import_record(connection, t, work, task, run, source, actor, synthetic=True)
    return result


def test_parallel_batch_example():
    examples = Path(__file__).resolve().parents[2] / 'docs' / 'examples'
    manifest = json.loads((examples / 'manifest.json').read_text(encoding='utf-8'))
    records = (examples / manifest['file']).read_text(encoding='utf-8').splitlines()
    assert manifest['synthetic'] is True and len(records) == manifest['count']
    works = [json.loads(line) for line in records]
    assert all(work['synthetic'] is True for work in works)
    assert [ingest(work) for work in works] == ['published', 'unchanged', 'review_required']
    assert [ingest(work) for work in works] == ['unchanged'] * 3
    with TestClient(app) as client:
        result = client.get('/api/achievements', params={'q': '模拟论文：'}).json()
        assert result['total'] == 1
        assert result['items'][0]['synthetic'] is True


def test_import_search_detail_portal(work):
    assert ingest(work) == 'published'
    with TestClient(app) as client:
        response = client.get('/api/achievements', params={'q': work['title']})
        assert response.status_code == 200
        data = response.json()
        assert data['total'] == 1
        assert isinstance(data['items'][0]['id'], str)
        assert data['items'][0]['synthetic'] is True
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
            empty = client.get('/api/statistics').json()
            assert empty['total'] == 0
            assert empty['by_type'] == {}
            assert empty['by_year'] == empty['by_field'] == []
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


def test_year_limit_changes_without_restarting(monkeypatch):
    from app import main

    class NewYear(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2031, 1, 1, tzinfo=tz)

    monkeypatch.setattr(main, 'datetime', NewYear)
    with TestClient(app) as client:
        assert client.get('/api/achievements?year=2032').status_code == 200
        assert client.get('/api/achievements?year=2033').status_code == 422
        assert client.get('/api/achievements?year=1899').status_code == 422
    parameters = app.openapi()['paths']['/api/achievements']['get']['parameters']
    year = next(p for p in parameters if p['name'] == 'year')
    assert year['schema']['anyOf'][0] == {'type': 'integer', 'minimum': 1900}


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


def test_statistics_distribution_and_snapshot(client, work):
    before = client.get('/api/statistics').json()
    topic_ids = {year: uuid.uuid4().int % 10**15 for year in (2023, 2024)}
    for year in (2023, 2024, 2024):
        identity = uuid.uuid4().int % 10**15
        record = dict(work, id=f'https://openalex.org/W{identity}', title=f'统计样本 {identity}',
                      publication_year=year, publication_date=f'{year}-01-01',
                      primary_topic={'id': f'https://openalex.org/T{topic_ids[year]}',
                                     'display_name': f'领域 {year}'})
        assert ingest(record) == 'published'

    data = client.get('/api/statistics').json()
    assert data['total'] == before['total'] + 3
    assert data['by_type']['paper'] == before['by_type'].get('paper', 0) + 3
    old = {row['year']: row['count'] for row in before['by_year']}
    old[2023] = old.get(2023, 0) + 1
    old[2024] = old.get(2024, 0) + 2
    assert data['by_year'] == [{'year': y, 'count': old[y]} for y in sorted(old)]
    assert sum(row['count'] for row in data['by_field']) == data['total']
    fields = {row['label']: row['count'] for row in data['by_field']}
    assert (fields['领域 2023'], fields['领域 2024']) == (1, 2)
    client.get('/api/statistics')
    snapshots = db.tables()['statistics_snapshot']
    with db.engine().connect() as conn:
        latest = conn.execute(select(snapshots).order_by(snapshots.c.id.desc())).first()
        assert latest.result_payload == data
        assert latest.sample_size == data['total']
        assert latest.data_cutoff_at == datetime.fromisoformat(data['generated_at']).replace(tzinfo=None)
