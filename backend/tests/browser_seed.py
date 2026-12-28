"""Synthetic browser fixtures. Called only inside the runner's disposable schema."""
import secrets
import uuid

from sqlalchemy import insert, select

from app import auth, db
from app.collect import ensure_context, import_record


def seed_browser_data():
    assert db.database_url().database.startswith('aasp_browser_')
    t = db.tables()
    password = secrets.token_urlsafe(24)
    auth.create_initial_admin('browser_admin', password)
    ids = {}
    with db.engine().begin() as connection:
        for name, role in [('browser_user', 'USER'), ('browser_scholar', 'SCHOLAR')]:
            account_id = connection.execute(insert(t['account']).values(login_name=name, role=role)).inserted_primary_key[0]
            connection.execute(insert(t['account_credential']).values(account_id=account_id, password_hash=auth.password_hash(password)))
            ids[name] = account_id
        actor, source = ensure_context(connection, t)
        connection.execute(insert(t['data_source']).values(
            name='专利隔离样本', entry_url='https://patents.google.com/', license_status='APPROVED',
            access_policy={'scope': 'isolated-fixture'}))
        run = str(uuid.uuid4())
        task = connection.execute(insert(t['ingestion_task']).values(
            source_id=source, requested_by=actor, run_id=run, parameters={'fixture': True},
        )).inserted_primary_key[0]
        work = {
            'id': 'https://openalex.org/W999999991234560', 'title': 'AASP browser fixture paper',
            'doi': 'https://doi.org/10.1234/aasp-browser-fixture',
            'type': 'article', 'publication_year': 2025, 'publication_date': '2025-01-01',
            'primary_topic': {'id': 'https://openalex.org/T1', 'display_name': 'Fixture topic'},
            'open_access': {'is_oa': True}, 'primary_location': {},
            'authorships': [{'author': {'id': 'https://openalex.org/A999999991234560',
                                      'display_name': 'Fixture Researcher'}, 'institutions': []}],
        }
        assert import_record(connection, t, work, task, run, source, actor, synthetic=True) == 'published'
        # 同来源修订走真实采集校验，供浏览器核对驳回后原公开版本和审计记录。
        changed = dict(work, title='AASP pending title correction')
        assert import_record(connection, t, changed, task, run, source, actor, synthetic=True) == 'review_required'
        # 第二条来自不同来源，避免在共享公开样本上制造两个同名来源链接。
        _, dblp = ensure_context(connection, t, 'dblp')
        other_run = str(uuid.uuid4())
        other_task = connection.execute(insert(t['ingestion_task']).values(
            source_id=dblp, requested_by=actor, run_id=other_run, parameters={'fixture': True},
        )).inserted_primary_key[0]
        duplicate = dict(id='https://dblp.org/rec/test/browser-fixture', title='AASP duplicate DOI',
                         type='article', publication_year=2025, doi=work['doi'], authorships=[])
        assert import_record(connection, t, duplicate, other_task, other_run, dblp, actor,
                             source_key='dblp', synthetic=True) == 'review_required'
        portal = connection.execute(select(t['scholar_portal'].c.id)).scalar_one()
        claim = connection.execute(insert(t['claim_application']).values(
            portal_id=portal, applicant_id=ids['browser_scholar'], request_key=uuid.uuid4().hex, status='APPROVED',
        )).inserted_primary_key[0]
        connection.execute(insert(t['portal_authorization']).values(
            portal_id=portal, account_id=ids['browser_scholar'], claim_id=claim,
        ))
        other = connection.execute(insert(t['scholar']).values(name='Other Fixture Scholar')).inserted_primary_key[0]
        other_portal = connection.execute(insert(t['scholar_portal']).values(scholar_id=other, public=False)).inserted_primary_key[0]
        claim_scholars = []
        for display_name in ('Claim Workflow Researcher', 'Withdrawal Workflow Researcher'):
            person = connection.execute(insert(t['scholar']).values(name=display_name)).inserted_primary_key[0]
            connection.execute(insert(t['scholar_portal']).values(scholar_id=person, public=True))
            claim_scholars.append(str(person))
    return {'AASP_E2E_PASSWORD': password, 'AASP_E2E_ADMIN': 'browser_admin', 'AASP_E2E_USER': 'browser_user',
            'AASP_E2E_SCHOLAR': 'browser_scholar', 'AASP_E2E_OTHER_PORTAL': str(other_portal),
            'AASP_E2E_CLAIM_SCHOLAR': claim_scholars[0], 'AASP_E2E_WITHDRAW_SCHOLAR': claim_scholars[1]}
