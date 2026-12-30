"""差量刷新只在每个场景的独立 MySQL 数据库执行。"""
import pytest
from sqlalchemy import select, update, text

from app import db
from maintenance import discovery_reconcile as job
from test_discovery_refresh import cached, current, results, work_fixture


def version(t):
    with db.engine().connect() as c:
        return job.state_of(c, t)


def mutate(t):
    with db.engine().begin() as c:
        c.execute(update(t['scholar']).values(name='Fixture Revised'))
        c.execute(update(t['institution']).values(name='Revised Lab'))
        c.execute(update(t['achievement']).values(year=2020))
    return version(t)


def snapshots(t):
    with db.engine().connect() as c:
        return [c.execute(select(t[k])).all() for k in (
            'discovery_state', 'discovery_dimension', 'discovery_rank', 'discovery_scholar')]


def test_reconcile(cached, client):
    original = snapshots(cached)
    rev = mutate(cached)
    before = results(client)
    job.reconcile(db.engine(), cached)
    assert snapshots(cached) == original and not current()
    job.reconcile(db.engine(), cached, rev)
    assert current() and results(client) == before
    assert snapshots(cached)[1][0].year == 2020
    job.reconcile(db.engine(), cached, version(cached))


def test_concurrent(cached, monkeypatch):
    rev = mutate(cached)
    original = snapshots(cached)
    real = job.calculate

    def write(*args):
        with db.engine().begin() as c:
            c.execute(update(cached['scholar']).values(name='Fixture Changed'))
        return real(*args)

    monkeypatch.setattr(job, 'calculate', write)
    with pytest.raises(RuntimeError, match='提交前'):
        job.reconcile(db.engine(), cached, rev)
    assert snapshots(cached) == original and not current()


def test_rollback(cached, monkeypatch):
    rev = mutate(cached)
    original = snapshots(cached)
    real = job.publish

    def fail(*args):
        real(*args)
        assert snapshots(cached) == original
        raise RuntimeError('注入失败')

    monkeypatch.setattr(job, 'publish', fail)
    with pytest.raises(RuntimeError, match='注入失败'):
        job.reconcile(db.engine(), cached, rev)
    assert snapshots(cached) == original and not current()


def test_guards(cached):
    rev = mutate(cached)
    with pytest.raises(RuntimeError, match='未批准'):
        job.reconcile(db.engine(), cached, (0, 0, 0))
    with db.engine().connect() as c:
        assert c.scalar(text("SELECT GET_LOCK('aasp_discovery_reconcile',0)")) == 1
        try:
            with pytest.raises(RuntimeError, match='已有'):
                job.reconcile(db.engine(), cached, rev)
        finally:
            c.execute(text("SELECT RELEASE_LOCK('aasp_discovery_reconcile')"))
    with db.engine().begin() as c:
        c.execute(update(cached['data_source']).values(license_status='DENIED'))
    with pytest.raises(RuntimeError, match='空快照'):
        job.reconcile(db.engine(), cached, version(cached))
    assert not current()


def test_keys():
    assert job.difference([(1,'a',1),(3,'b',3)], [(2,'b'),(3,'b')], 1, 2) == ([1],[(2,'b')],2)
    with pytest.raises(RuntimeError, match='超过'):
        job.difference([], [(1,),(2,)], 1, 1)
    with pytest.raises(RuntimeError, match='重复'):
        job.difference([(1,1),(1,2)], [], 1, 2)

def test_change_during_commit(cached, monkeypatch):
    rev = mutate(cached)
    original = snapshots(cached)
    state = job.state_of

    def check(conn, tables, lock=False):
        if not lock and conn.info.get('write_started'):
            with db.engine().begin() as writer:
                writer.execute(update(cached['institution']).values(name='Another institution'))
        result = state(conn, tables, lock)
        if lock:
            conn.info['write_started'] = True
        return result

    monkeypatch.setattr(job, 'state_of', check)
    with pytest.raises(RuntimeError, match='写入期间'):
        job.reconcile(db.engine(), cached, rev)
    assert snapshots(cached) == original and not current()


def test_same_values(cached):
    original = snapshots(cached)
    with db.engine().begin() as c:
        c.execute(update(cached['scholar']).values(name=cached['scholar'].c.name))
    assert not current()
    job.reconcile(db.engine(), cached, version(cached))
    assert snapshots(cached)[1:] == original[1:] and current()


def test_mixed_type_order(cached):
    from test_public_chain import ingest, work_fixture

    for kind in ('award', 'project', 'patent'):
        work = work_fixture.__wrapped__()
        assert ingest(work) == 'published'
        with db.engine().begin() as conn:
            a = cached['achievement']
            conn.execute(update(a).where(a.c.title == work['title']).values(
                achievement_type=kind, synthetic=False))
    rev = version(cached)
    job.reconcile(db.engine(), cached)
    assert not current()
    job.reconcile(db.engine(), cached, rev)
    assert current()
    dim = cached['discovery_dimension']
    with db.engine().connect() as conn:
        assert sorted(conn.scalars(select(dim.c.achievement_type))) == ['award', 'paper', 'patent', 'project']
