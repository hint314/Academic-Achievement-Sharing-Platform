"""1 号集成验收。探针和升级样本仅存在于测试环境。"""
import shutil

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app import db
from app.main import app, create_app


def test_mount_and_rollback():
    probe = APIRouter()
    path = '/api/p01-probe'

    @probe.get(path)
    def sample():
        return {'synthetic': True}

    for instance, expected in [(app, 404), (create_app(probe), 200), (create_app(), 404), (app, 404)]:
        with TestClient(instance) as client:
            response = client.get(path)
            assert response.status_code == expected
            if expected == 200:
                assert response.json() == {'synthetic': True}
            else:
                assert instance.openapi() == app.openapi()
            assert client.get('/api/health').json()['status'] == 'ok'
            assert client.get('/api/achievements').status_code == 200
            assert client.get('/api/statistics').status_code == 200
            assert client.get('/api/achievements?year=1').status_code == 422


def test_upgrade_and_replay(tmp_path, monkeypatch):
    directory = tmp_path / 'migrations'
    shutil.copytree(db.ROOT / 'migrations', directory)
    monkeypatch.setattr(db, 'ROOT', tmp_path)
    script = directory / '101_99_probe.sql'
    script.write_text('CREATE TABLE p01_probe (id INT PRIMARY KEY); INSERT INTO p01_probe VALUES (1);')
    with db.engine().connect() as conn:
        assert conn.engine.url.database.startswith('aasp_test_')
    try:
        db.migrate()
        db.migrate()
        with db.engine().connect() as conn:
            assert conn.exec_driver_sql('SELECT id FROM p01_probe').all() == [(1,)]
        script.write_text('SELECT 1;')
        with pytest.raises(RuntimeError, match='modified'):
            db.migrate()
        script.unlink()
        with pytest.raises(RuntimeError, match='missing'):
            db.migrate()
    finally:
        with db.engine().begin() as conn:
            conn.exec_driver_sql('DROP TABLE IF EXISTS p01_probe')
            conn.exec_driver_sql('DELETE FROM schema_migration WHERE name=%s', (script.name,))
        db.tables.cache_clear()


def test_parallel_migration_numbers(tmp_path):
    for name in ['104_01_import.sql', '101_01_index.sql']:
        (tmp_path / name).write_text('SELECT 1;')
    assert [p.name for p, *_ in db.pending_migrations(tmp_path, {})] == [
        '101_01_index.sql', '104_01_import.sql']
    (tmp_path / '104_01_other.sql').touch()
    with pytest.raises(ValueError, match='Duplicate'):
        db.pending_migrations(tmp_path, {})


@pytest.mark.parametrize('name', ['005_new.sql', '101_00_new.sql', '111_1_new.sql', '112_01_new.sql'])
def test_invalid_number(tmp_path, name):
    (tmp_path / name).touch()
    with pytest.raises(ValueError, match='Invalid'):
        db.pending_migrations(tmp_path, {})


@pytest.mark.parametrize('path', ['/statistics', '/achievements/{other_id}', '/admin/collection-tasks',
                                  '/admin/reviews/{other_id}'])
def test_conflicting_router(path):
    module = APIRouter(prefix='/api')
    module.add_api_route(path, lambda: {})
    with pytest.raises(ValueError, match='Duplicate route'):
        create_app(module)
