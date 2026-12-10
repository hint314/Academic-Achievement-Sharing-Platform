"""Accounts and grants for disposable-schema tests only."""
import uuid
from sqlalchemy import insert
from app import auth, db

PASSWORD = 'test-only-long-password-2026'
WEB = {'X-AASP-Client': 'web'}


def name():
    return 'test_' + uuid.uuid4().hex[:20]


def create_account(role='USER', active=True):
    username = name()
    t = db.tables()
    with db.engine().begin() as connection:
        account_id = connection.execute(insert(t['account']).values(login_name=username, role=role, active=active)).inserted_primary_key[0]
        connection.execute(insert(t['account_credential']).values(account_id=account_id, password_hash=auth.password_hash(PASSWORD)))
    return {'id': account_id, 'login_name': username, 'password': PASSWORD}


def login(client, account):
    response = client.post('/api/auth/login', json={key: account[key] for key in ('login_name', 'password')})
    assert response.status_code == 200, response.text
    return response.json()


def csrf(session):
    return {'X-CSRF-Token': session['csrf_token']}


def make_portal(account):
    t = db.tables()
    with db.engine().begin() as connection:
        scholar = connection.execute(insert(t['scholar']).values(name=name())).inserted_primary_key[0]
        portal = connection.execute(insert(t['scholar_portal']).values(scholar_id=scholar, public=False)).inserted_primary_key[0]
        claim = connection.execute(insert(t['claim_application']).values(
            portal_id=portal, applicant_id=account['id'], request_key=uuid.uuid4().hex, status='APPROVED',
        )).inserted_primary_key[0]
        connection.execute(insert(t['portal_authorization']).values(portal_id=portal, account_id=account['id'], claim_id=claim))
    return portal
