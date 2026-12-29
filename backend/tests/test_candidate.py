"""仅在隔离库安装检索和统计快照。"""
import pytest
from sqlalchemy import text

from app import candidate, db
from app.discovery_refresh import refresh
from test_public_chain import work_fixture
from test_search_snapshot import apply, indexed


def test_missing_snapshots(fresh_mysql):
    with pytest.raises(RuntimeError, match='尚未就绪'):
        candidate.create()


def test_candidate_gate(indexed):
    apply('enable_statistics_cache.sql')
    apply('enable_discovery.sql')
    with pytest.raises(RuntimeError, match='尚未就绪'):
        candidate.create()
    with db.engine().execution_options(isolation_level='REPEATABLE READ').begin() as conn:
        refresh(conn, db.tables())
    assert candidate.create() is candidate.app
    with db.engine().begin() as conn:
        conn.execute(text('UPDATE discovery_dimension SET n = n + 1'))
    with pytest.raises(RuntimeError, match='不一致'):
        candidate.create()
    with db.engine().begin() as conn:
        conn.execute(text('UPDATE discovery_dimension SET n = n - 1'))
        conn.execute(text("UPDATE data_source SET license_status = 'DENIED'"))
    with pytest.raises(RuntimeError, match='尚未就绪'):
        candidate.create()
