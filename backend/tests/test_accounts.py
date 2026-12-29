"""Exercise authentication and authorization through real MySQL transactions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from http.cookies import SimpleCookie

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert, select, update

from app import auth, db
from app.main import app
from factories import PASSWORD, WEB, create_account, csrf, login, make_portal, name


def test_registration_hashes_password_and_persists_cookie_session(client):
    username = name()
    response = client.post('/api/auth/register', json={'login_name': username, 'password': PASSWORD})
    assert response.status_code == 201
    data = response.json()
    assert data['account']['role'] == 'USER'
    assert data['account']['active'] is True
    assert isinstance(data['account']['id'], str)
    assert PASSWORD not in response.text and 'password_hash' not in response.text
    cookie = response.headers['set-cookie']
    assert 'HttpOnly' in cookie and 'SameSite=lax' in cookie and 'Path=/api' in cookie
    assert 'Max-Age=28800' in cookie
    assert response.headers['cache-control'] == 'no-store'
    token = client.cookies.get(auth.COOKIE)
    with db.engine().connect() as connection:
        t = db.tables()
        stored = connection.execute(select(t['account_credential'].c.password_hash)
                                    .where(t['account_credential'].c.account_id == data['account']['id'])).scalar_one()
        assert stored.startswith('scrypt$') and PASSWORD not in stored
        assert auth.verify_password(PASSWORD, stored)
        assert not auth.verify_password(PASSWORD + 'wrong', stored)
        assert connection.execute(select(t['auth_session'].c.token_hash)
                                  .where(t['auth_session'].c.account_id == data['account']['id'])).scalar_one() == auth.token_digest(token)
    with TestClient(app) as reloaded:
        assert reloaded.get('/api/auth/me', headers={'Cookie': f'{auth.COOKIE}={token}'}).json()['account'] == data['account']
    assert client.get('/api/me/portals').json() == {'items': []}


def test_registration_rejects_self_promotion_duplicates_and_redacts_invalid_input(client):
    username = name()
    injected = client.post('/api/auth/register', json={'login_name': username, 'password': PASSWORD, 'role': 'ADMIN'})
    assert injected.status_code == 422
    assert PASSWORD not in injected.text
    secret = 'short-secret'
    assert client.post('/api/auth/register', json={'login_name': username, 'password': secret}).status_code == 201
    duplicate = client.post('/api/auth/register', json={'login_name': ' ' + username.upper() + ' ', 'password': PASSWORD})
    assert duplicate.status_code == 409
    too_short = 'sensitive!'
    invalid = client.post('/api/auth/register', json={'login_name': name(), 'password': too_short})
    assert invalid.status_code == 422 and too_short not in invalid.text
    assert client.post('/api/auth/register', json={'login_name': 'admin', 'password': PASSWORD}).status_code == 422


def test_login_failure_does_not_reveal_account_existence(client):
    account = create_account()
    errors = []
    for username, password in ((account['login_name'], 'wrong'), (name(), PASSWORD)):
        response = client.post('/api/auth/login', json={'login_name': username, 'password': password})
        assert response.status_code == 401
        assert 'set-cookie' not in response.headers
        errors.append(response.json())
    assert errors[0] == errors[1]


def test_login_rotates_session_and_logout_prevents_replay(client):
    account = create_account()
    first = login(client, account)
    old_token = client.cookies.get(auth.COOKIE)
    second = login(client, account)
    token = client.cookies.get(auth.COOKIE)
    assert token != old_token and first['csrf_token'] != second['csrf_token']
    assert client.get('/api/auth/me', headers={'Cookie': f'{auth.COOKIE}={old_token}'}).status_code == 401
    assert client.post('/api/auth/logout', json={}).status_code == 403
    assert client.post('/api/auth/logout', json={}, headers=csrf(first)).status_code == 403
    assert client.get('/api/auth/me').status_code == 200
    assert client.post('/api/auth/logout', json={}, headers=csrf(second)).status_code == 200
    assert client.cookies.get(auth.COOKIE) is None
    assert client.get('/api/auth/me', headers={'Cookie': f'{auth.COOKIE}={token}'}).status_code == 401


def test_expired_session_and_bearer_header_are_not_accepted(client):
    account = create_account()
    login(client, account)
    token = client.cookies.get(auth.COOKIE)
    with db.engine().begin() as connection:
        s = db.tables()['auth_session']
        connection.execute(update(s).where(s.c.token_hash == auth.token_digest(token)).values(expires_at=auth.now() - timedelta(seconds=1)))
    assert client.get('/api/auth/me').status_code == 401
    client.cookies.clear()
    assert client.get('/api/auth/me', headers={'Authorization': f'Bearer {token}'}).status_code == 401


def test_visitors_and_users_cannot_access_admin_or_private_portals(client):
    assert client.get('/api/admin/accounts').status_code == 401
    account = create_account()
    session = login(client, account)
    assert client.get('/api/admin/accounts').status_code == 403
    assert client.patch('/api/admin/accounts/' + str(account['id']) + '/status', json={
        'active': False, 'reason': '测试停用',
    }, headers=csrf(session)).status_code == 403
    assert client.get('/api/me/portals/999999').status_code == 403
    assert client.get('/api/achievements').status_code == 200


def test_scholar_access_requires_own_resource_grant_and_current_role(client, admin_account):
    owner, other = create_account('SCHOLAR'), create_account('SCHOLAR')
    own_portal, other_portal = make_portal(owner), make_portal(other)
    login(client, owner)
    assert [row['id'] for row in client.get('/api/me/portals').json()['items']] == [str(own_portal)]
    assert client.get(f'/api/me/portals/{own_portal}').json()['can_manage'] is True
    assert client.get(f'/api/me/portals/{other_portal}').status_code == 403
    with db.engine().begin() as connection:
        connection.execute(update(db.tables()['account']).where(db.tables()['account'].c.id == owner['id']).values(role='USER'))
    assert client.get('/api/auth/me').json()['account']['role'] == 'USER'
    assert client.get('/api/me/portals').json()['items'] == []
    assert client.get(f'/api/me/portals/{own_portal}').status_code == 403
    login(client, other)
    with db.engine().begin() as connection:
        grant = db.tables()['portal_authorization']
        connection.execute(delete(grant).where(grant.c.portal_id == other_portal))
    assert client.get(f'/api/me/portals/{other_portal}').status_code == 403
    login(client, admin_account)
    assert client.get(f'/api/me/portals/{other_portal}').status_code == 200


def test_admin_disables_all_sessions_and_reactivation_requires_new_login(client, admin_account):
    account = create_account()
    with TestClient(app, headers=WEB, client=(name(), 50000)) as user:
        login(user, account)
        token = user.cookies.get(auth.COOKIE)
        with TestClient(app, headers=WEB, client=(name(), 50000)) as another_device:
            login(another_device, account)
            session = login(client, admin_account)
            assert client.get('/api/admin/accounts').status_code == 200
            path = f"/api/admin/accounts/{account['id']}/status"
            assert client.patch(path, json={'active': False, 'reason': '测试停用'}).status_code == 403
            result = client.patch(path, json={'active': False, 'reason': '测试停用'}, headers=csrf(session))
            assert result.status_code == 200 and result.json()['active'] is False
            assert user.get('/api/auth/me').status_code == 401
            assert another_device.get('/api/auth/me').status_code == 401
        assert user.post('/api/auth/login', json={'login_name': account['login_name'], 'password': PASSWORD}).status_code == 401
        assert client.patch(path, json={'active': True, 'reason': '测试启用'}, headers=csrf(session)).status_code == 200
        assert user.get('/api/auth/me', headers={'Cookie': f'{auth.COOKIE}={token}'}).status_code == 401
        login(user, account)
        assert user.get('/api/auth/me').status_code == 200
    with db.engine().connect() as connection:
        log = db.tables()['audit_log']
        actions = connection.execute(select(log.c.action).where(log.c.entity_id == account['id'])).scalars().all()
        assert 'ACCOUNT_DISABLED' in actions and 'ACCOUNT_ENABLED' in actions


def test_bootstrap_is_single_use_and_admin_cannot_be_disabled(client, admin_account):
    with pytest.raises(ValueError, match='已存在管理员'):
        auth.create_initial_admin(name(), PASSWORD)
    session = login(client, admin_account)
    assert client.patch(f"/api/admin/accounts/{admin_account['id']}/status", json={
        'active': False, 'reason': '不能停用管理员',
    }, headers=csrf(session)).status_code == 409
    assert client.get('/api/auth/me').status_code == 200


def test_legacy_import_actor_has_no_login_and_is_not_managed_as_a_human(client, admin_account):
    rejected = client.post('/api/auth/login', json={'login_name': 'system-import', 'password': PASSWORD})
    assert rejected.status_code == 401
    login(client, admin_account)
    response = client.get('/api/admin/accounts?page_size=100')
    assert 'system-import' not in [row['login_name'] for row in response.json()['items']]
    assert 'password_hash' not in response.text and PASSWORD not in response.text


def test_request_origin_custom_header_and_csrf_are_enforced(client):
    payload = {'login_name': name(), 'password': PASSWORD}
    with TestClient(app) as anonymous:
        assert anonymous.post('/api/auth/register', json=payload).status_code == 403
    assert client.post('/api/auth/register', json=payload, headers={'Origin': 'https://attacker.example'}).status_code == 403
    assert client.post('/api/auth/register', json=payload, headers={'Sec-Fetch-Site': 'cross-site'}).status_code == 403
    assert client.post('/api/auth/register', json=payload, headers={'Origin': 'http://127.0.0.1:5173'}).status_code == 201
    response = client.options('/api/auth/login', headers={
        'Origin': 'https://attacker.example', 'Access-Control-Request-Method': 'POST',
        'Access-Control-Request-Headers': 'X-AASP-Client, Content-Type',
    })
    assert 'access-control-allow-origin' not in response.headers
    good = client.options('/api/auth/login', headers={
        'Origin': 'http://127.0.0.1:5173', 'Access-Control-Request-Method': 'POST',
        'Access-Control-Request-Headers': 'X-AASP-Client, Content-Type',
    })
    assert good.status_code == 200 and good.headers['access-control-allow-credentials'] == 'true'


def test_login_rate_limit_persists_and_window_expires(client):
    account = create_account()
    payload = {'login_name': account['login_name'], 'password': 'wrong'}
    for _ in range(10):
        assert client.post('/api/auth/login', json=payload).status_code == 401
    limited = client.post('/api/auth/login', json={'login_name': account['login_name'], 'password': PASSWORD})
    assert limited.status_code == 429 and int(limited.headers['Retry-After']) > 0
    with TestClient(app, headers=WEB, client=(name(), 50000)) as restarted:
        assert restarted.post('/api/auth/login', json=payload).status_code == 429
    with db.engine().begin() as connection:
        t = db.tables()['auth_rate_limit']
        connection.execute(update(t).values(window_start=auth.now() - timedelta(hours=2)))
    login(client, account)


def test_rate_limit_is_atomic_under_concurrent_requests():
    key = name()
    def attempt(_):
        try:
            auth.consume_attempt('concurrency-test', key, 5, timedelta(minutes=1))
            return True
        except HTTPException as error:
            assert error.status_code == 429
            return False
    with ThreadPoolExecutor(max_workers=8) as executor:
        assert sum(executor.map(attempt, range(12))) == 5


def test_registration_rolls_back_if_audit_cannot_commit(client, monkeypatch):
    username = name()
    def broken_audit(*args, **kwargs):
        raise RuntimeError('Simulated audit failure')
    monkeypatch.setattr(auth, 'audit', broken_audit)
    with pytest.raises(RuntimeError, match='Simulated audit failure'):
        client.post('/api/auth/register', json={'login_name': username, 'password': PASSWORD})
    with db.engine().connect() as connection:
        a = db.tables()['account']
        assert connection.execute(select(a.c.id).where(a.c.login_name == username)).first() is None


def test_secure_cookie_setting_is_available_for_https(client, monkeypatch):
    monkeypatch.setenv('AASP_COOKIE_SECURE', 'true')
    response = client.post('/api/auth/register', json={'login_name': name(), 'password': PASSWORD})
    assert response.status_code == 201
    cookie = SimpleCookie()
    cookie.load(response.headers['set-cookie'])
    assert cookie[auth.COOKIE]['secure'] is True


@pytest.mark.parametrize('role', ['USER', 'SCHOLAR', 'ADMIN'])
def test_change_own_password_revokes_all_sessions(client, role):
    account = create_account(role)
    session = login(client, account)
    new = PASSWORD + '-changed'
    payload = {'current_password': PASSWORD, 'new_password': new}
    path = '/api/auth/password'
    with TestClient(app, headers=WEB) as other:
        assert other.post(path, json=payload).status_code == 401
        login(other, account)
        result = client.post(path, json=payload, headers=csrf(session))
        assert result.status_code == 200 and PASSWORD not in result.text
        assert client.cookies.get(auth.COOKIE) is None
        assert other.get('/api/auth/me').status_code == 401
    assert client.post('/api/auth/login', json={'login_name': account['login_name'],
                                                'password': PASSWORD}).status_code == 401
    assert login(client, {**account, 'password': new})['account']['role'] == role


def test_password_change_validation_and_limit(client):
    account = create_account()
    session = login(client, account)
    path = '/api/auth/password'
    payload = {'current_password': PASSWORD, 'new_password': PASSWORD + '-changed'}
    assert client.post(path, json=payload).status_code == 403
    for bad in [{'account_id': 1}, {'new_password': 'short'}, {'new_password': PASSWORD}]:
        result = client.post(path, json={**payload, **bad}, headers=csrf(session))
        assert result.status_code == 422 and PASSWORD not in result.text
    for _ in range(4):
        result = client.post(path, json={**payload, 'current_password': 'wrong'}, headers=csrf(session))
        assert result.status_code == 422 and '当前密码不正确' in result.text
    assert client.post(path, json=payload, headers=csrf(session)).status_code == 429
    assert client.get('/api/auth/me').status_code == 200
    assert login(client, account)['account']['id'] == str(account['id'])
