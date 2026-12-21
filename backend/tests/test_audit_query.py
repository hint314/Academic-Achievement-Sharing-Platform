"""用本地会话和隔离库验证审计查询。"""
from datetime import datetime

import pytest
from sqlalchemy import insert

from app import db
from factories import create_account, login

PATH = '/api/admin/audit-logs'


def test_access(client):
    assert client.get(PATH).status_code == 401
    login(client, create_account())
    response = client.get(PATH)
    assert response.status_code == 403
    assert response.headers['cache-control'] == 'no-store'


def test_filters_page_and_privacy(admin_client, admin_account):
    actor = admin_account['id']
    log = db.tables()['audit_log']
    with db.engine().begin() as conn:
        def add(hour, result='FAILED', account=actor):
            return str(conn.execute(insert(log).values(
                actor_id=account, entity_type='account', entity_id=None, action='LOGIN',
                result=result, created_at=datetime(2020, 1, 1, hour),
                trace_id='private-trace', details={'token': 'private-secret'},
            )).inserted_primary_key[0])

        add(0)
        first, second = add(1), add(1)
        add(1, 'SUCCESS')
        anonymous = add(1, 'REJECTED', None)
        add(1, account=None)
        add(2)

    window = {'start_at': '2020-01-01T09:00:00+08:00', 'end_at': '2020-01-01T02:00:00Z'}
    params = dict(window, actor_id=actor, result='FAILED', page_size=1)
    for page, expected in enumerate([second, first], 1):
        response = admin_client.get(PATH, params=dict(params, page=page))
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        assert response.json() == {
            'page': page, 'page_size': 1, 'total': 2,
            'items': [{'id': expected, 'actor_id': str(actor), 'entity_id': None,
                       'entity_type': 'account', 'action': 'LOGIN', 'result': 'FAILED',
                       'created_at': '2020-01-01T01:00:00Z'}],
        }
    assert admin_client.get(PATH, params=dict(params, page=3)).json()['items'] == []
    data = admin_client.get(PATH, params=dict(window, result='REJECTED')).json()
    assert data['total'] == 1 and data['items'][0]['id'] == anonymous
    assert data['items'][0]['actor_id'] is None
    assert 'private-' not in str(data)


@pytest.mark.parametrize('params', [
    {'page': 0}, {'page_size': 101}, {'actor_id': 0}, {'result': 'INVALID'},
    {'start_at': '2020-01-01T00:00:00'}, {'end_at': '1234567890'},
    {'start_at': '2020-01-02T00:00:00Z', 'end_at': '2020-01-01T00:00:00Z'},
])
def test_invalid_filters(admin_client, params):
    assert admin_client.get(PATH, params=params).status_code == 422


def test_existing_audit_survives_upgrade(tmp_path, monkeypatch, client):
    """从 001–004 的旧库升级到当前全部迁移，再重放一次。"""
    import shutil
    from conftest import temporary_mysql_database

    root = db.ROOT
    directory = tmp_path / 'migrations'
    directory.mkdir()
    for script in (root / 'migrations').glob('00*.sql'):
        shutil.copy2(script, directory)
    monkeypatch.setattr(db, 'ROOT', tmp_path)
    with temporary_mysql_database():
        admin = create_account(role='ADMIN')
        with db.engine().begin() as conn:
            key = conn.execute(insert(db.tables()['audit_log']).values(
                actor_id=admin['id'], entity_type='account', entity_id=admin['id'],
                action='LEGACY', trace_id='old-trace', details={'password': 'hidden'},
            )).inserted_primary_key[0]
        monkeypatch.setattr(db, 'ROOT', root)
        db.migrate()
        db.migrate()
        assert 'review_command' in db.tables()
        login(client, admin)
        response = client.get(PATH)
        assert response.status_code == 200
        assert 'hidden' not in response.text
        entry = next(row for row in response.json()['items'] if row['id'] == str(key))
        assert entry['action'] == 'LEGACY' and entry['entity_id'] == str(admin['id'])
