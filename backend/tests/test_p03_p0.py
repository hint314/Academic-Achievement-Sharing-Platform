"""本地隔离库的机构统计、匹配分流及审计保护验收。"""
from copy import deepcopy
from pathlib import Path
import secrets

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.exc import DBAPIError

from app import db, matching
from test_public_chain import ingest, work_fixture


def test_ranking(fresh_mysql, work, client):
    url = '/api/statistics/institutions'
    orgs = [dict(id=f'https://openalex.org/I{i}', display_name=f'Lab {i}', type='education',
                 country_code='CN') for i in (11, 12)]
    work['authorships'][0]['institutions'] = orgs
    work['authorships'].append(dict(author=dict(id='https://openalex.org/A98', display_name='Other'),
                                    institutions=orgs[:1]))
    assert ingest(work) == 'published'
    assert client.get(url).json()['items'] == []
    t = db.tables()
    with db.engine().begin() as conn:
        conn.execute(update(t['achievement']).values(synthetic=False))
        conn.execute(update(t['achievement_scholar']).values(
            institution_id=conn.scalar(select(t['institution'].c.id).where(t['institution'].c.name == 'Lab 11'))))
    result = client.get(url).json()
    assert result['sample_size'] == 1
    assert [(x['name'], x['count'], x['rank']) for x in result['items']] == [
        ('Lab 11', 1, 1), ('Lab 12', 1, 1)]
    with db.engine().begin() as conn:
        conn.execute(update(t['data_source']).values(license_status='PENDING'))
    assert client.get(url).json()['items'] == []


def test_candidate_routing(fresh_mysql, work):
    assert [matching.decision(x) for x in (.7499, .75, .8999, .90)] == [
        'independent', 'review', 'review', 'auto']
    assert matching.decision(1, True) == 'review'
    work['primary_location'] = {'source': {'display_name': 'Journal'}}
    assert ingest(work) == 'published'
    for index, venue in enumerate(('', 'Journal'), 1):
        other = deepcopy(work)
        other.update(id=work['id']+str(index), primary_location={'source': {'display_name': venue}})
        assert ingest(other) == 'review_required'
        assert ingest(other) == 'unchanged'
    with db.engine().connect() as conn:
        e = db.tables()['etl_record_result']
        hits = conn.scalars(select(e.c.normalized_payload).where(
            e.c.status == 'REVIEW_REQUIRED').order_by(e.c.id)).all()
        assert [(h['score'], h['decision'], h['policy']) for h in hits] == [
            (.8, 'review', 'source_review'), (.9, 'auto', 'source_review')]
    work.update(id=work['id']+'3', title='Completely unrelated')
    assert ingest(work) == 'published'


@pytest.fixture(autouse=True)
def enable_matching(monkeypatch):
    monkeypatch.setenv('AASP_PAPER_MATCHING', '1')


def test_missing_year_and_conflicting_source(fresh_mysql, work):
    work.pop('publication_date')
    work.pop('publication_year')
    assert ingest(work) == 'published'
    assert ingest(dict(work, id=work['id']+'1')) == 'published'
    base = dict(work, id=work['id']+'2', doi='10.1000/p03-scope')
    assert ingest(base) == 'published'
    t = db.tables()
    with db.engine().begin() as conn:
        conn.execute(update(t['achievement']).where(
            t['achievement'].c.canonical_key == base['doi']).values(synthetic=False))
    assert ingest(dict(base, id=work['id']+'3')) == 'review_required'
    with db.engine().connect() as conn:
        from app.reviews import blockers_for, review_statement
        row = conn.execute(review_statement(t).where(
            t['etl_record_result'].c.status == 'REVIEW_REQUIRED')).one()
        assert 'MAPPING_CONFLICT' in blockers_for(row, 'CANDIDATE_DUPLICATE')


def test_cross_entry_review(fresh_mysql, work, tmp_path):
    from app.main import app
    from factories import create_account
    from test_reviews import action, import_one, logged_client

    assert ingest(work) == 'published'
    other = dict(work, id=work['id']+'1', synthetic=True)
    receipt = import_one(tmp_path / 'batch', other)
    assert receipt['status'] == 'review_required'
    with logged_client(app, create_account(role='ADMIN')) as admin:
        rid = receipt['etl_result_id']
        detail = admin.get(f'/api/admin/reviews/{rid}').json()
        assert detail['proposed']['score'] == .8
        assert action(admin, rid).status_code == 200
        assert admin.get('/api/achievements').json()['total'] == 1
    with db.engine().connect() as conn:
        mapping = db.tables()['achievement_source']
        links = conn.execute(select(mapping)).all()
        assert len(links) == 2 and len({x.achievement_id for x in links}) == 1
        reviewed = next(x for x in links if x.reviewed_by is not None)
        assert reviewed.source_values['score'] == .8


def test_version_proof(fresh_mysql, work):
    from app.reviews import only_field_changes

    assert ingest(work) == 'published'
    t = db.tables()
    proposal = dict(policy='source_review', target_version='1')
    with db.engine().begin() as conn:
        conn.execute(update(t['achievement']).values(version=3))
        work_row = conn.execute(select(t['achievement'])).one()
        revision = t['achievement_revision']
        fields = dict(achievement_id=work_row.id, snapshot={}, rule_version='catalog-v1', reason='维护辅助领域')
        conn.execute(revision.insert().values(**fields, aggregate_version=3))
        assert not only_field_changes(conn, t, work_row, proposal)
        conn.execute(revision.insert().values(**fields, aggregate_version=2))
        assert only_field_changes(conn, t, work_row, proposal)
        assert not only_field_changes(conn, t, work_row, dict(target_version='1'))
        conn.execute(update(revision).where(revision.c.aggregate_version == 2).values(rule_version='other'))
        assert not only_field_changes(conn, t, work_row, proposal)


def test_append_only(fresh_mysql):
    url = db.database_url()
    assert url.host == '127.0.0.1' and url.database.startswith('aasp_test_')
    user, password = 'log_' + secrets.token_hex(8), secrets.token_hex(24)
    role = create_engine(url.set(username=user, password=password), hide_parameters=True)
    with db.engine().connect().execution_options(isolation_level='AUTOCOMMIT') as admin:
        sql = (Path(__file__).parents[1] / 'audit_append_only.sql').read_text(encoding='utf8')
        for statement in sql.split(';'):
            if statement.strip():
                admin.exec_driver_sql(statement)
        admin.exec_driver_sql("CREATE USER %s@'127.0.0.1' IDENTIFIED BY %s", (user, password))
        try:
            admin.exec_driver_sql("GRANT SELECT, INSERT ON audit_log TO %s@'127.0.0.1'", (user,))
            changes = ["UPDATE audit_log SET action='MODIFIED'", "DELETE FROM audit_log"]
            with role.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
                conn.exec_driver_sql("INSERT INTO audit_log(entity_type,action,trace_id,details) "
                                     "VALUES ('fixture','CREATE','test',JSON_OBJECT())")
                for query in changes + ['TRUNCATE TABLE audit_log', 'DROP TABLE audit_log']:
                    with pytest.raises(DBAPIError) as exc:
                        conn.exec_driver_sql(query)
                    assert exc.value.orig.args[0] == 1142
            for query in changes:
                with pytest.raises(DBAPIError) as exc:
                    admin.exec_driver_sql(query)
                assert exc.value.orig.args[0] == 1644
            assert admin.exec_driver_sql('SELECT action FROM audit_log').scalars().all() == ['CREATE']
        finally:
            role.dispose()
            admin.exec_driver_sql("DROP USER %s@'127.0.0.1'", (user,))
