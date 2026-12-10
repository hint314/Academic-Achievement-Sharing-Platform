"""Every API test shares a disposable MySQL schema, never the development schema."""
import os
import uuid

import pytest
from sqlalchemy import create_engine

from app import db
from app import auth
from app.collect import ensure_context
from app.main import app
from fastapi.testclient import TestClient
from factories import PASSWORD, WEB, csrf, login, name


@pytest.fixture(scope='session', autouse=True)
def isolated_mysql():
    original_url = db.database_url()
    password = os.getenv('AASP_LOCAL_ROOT_PASSWORD')
    if not password:
        pytest.fail('Tests require the isolated local MySQL from scripts/start-local.cmd')
    name = 'aasp_test_' + uuid.uuid4().hex
    test_url = original_url.set(username='root', password=password, database=name)
    db.engine.cache_clear()
    db.tables.cache_clear()
    os.environ['DATABASE_URL'] = test_url.render_as_string(hide_password=False)
    try:
        db.migrate()
        yield
    finally:
        db.engine().dispose()
        db.engine.cache_clear()
        db.tables.cache_clear()
        admin = create_engine(test_url.set(database=''), isolation_level='AUTOCOMMIT')
        assert name.startswith('aasp_test_') and name.isidentifier()
        with admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS `{name}`')
        admin.dispose()
        os.environ['DATABASE_URL'] = original_url.render_as_string(hide_password=False)


@pytest.fixture
def client():
    with TestClient(app, headers=WEB, client=(name(), 50000)) as value:
        yield value


@pytest.fixture(scope='session')
def admin_account(isolated_mysql):
    with db.engine().begin() as connection:
        ensure_context(connection, db.tables())
    username = name()
    account_id = auth.create_initial_admin(username, PASSWORD)
    return {'id': int(account_id), 'login_name': username, 'password': PASSWORD}


@pytest.fixture(scope='session')
def admin_session(admin_account):
    with TestClient(app, headers=WEB, client=(name(), 50000)) as value:
        session = login(value, admin_account)
        return value.cookies.get(auth.COOKIE), session


@pytest.fixture
def admin_client(admin_session):
    token, session = admin_session
    with TestClient(app, headers={**WEB, **csrf(session)}, cookies={auth.COOKIE: token}, client=(name(), 50000)) as value:
        yield value
