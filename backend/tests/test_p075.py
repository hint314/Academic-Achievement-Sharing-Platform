"""助手开放证据与摘要补齐的隔离回归。"""
import json
import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import text
from app import db, literature
from app.collect import open_abstract
from maintenance.backfill_abstracts import backfill
from test_public_chain import ingest, work_fixture
from test_assistant import ask


def paper():
    return dict(work_fixture.__wrapped__(), doi='https://doi.org/10.1234/sample',
                primary_location={'license': 'cc-by'}, abstract_inverted_index={'Rain': [0, 2], 'in': [1]})


@pytest.mark.parametrize('value', [{'x': [1]}, {'a': [0], 'b': [0]}, {'x': [True]}, {'x': [9000]},
                                   {'a@b.com': [0]}, {'x': []}, {'x': [0, 2]}, {'x' * 6001: [0]}])
def test_reject_invalid_index(value):
    assert open_abstract(dict(paper(), abstract_inverted_index=value)) is None


def test_ingest_and_replay(fresh_mysql):
    work = paper()
    assert open_abstract(dict(work, primary_location={})) is None
    assert ingest(work) == 'published'
    with db.engine().begin() as conn:
        assert conn.scalar(text('SELECT abstract_text FROM achievement')) == 'Rain in Rain'
        conn.execute(text('UPDATE achievement SET synthetic=0, abstract_text=NULL'))
    assert backfill([dict(work, id='https://openalex.org/W3456')], True) == 0
    assert backfill([work]) == 1
    assert backfill([work], True) == 1
    assert backfill([work], True) == 0


def test_compare_open(ask, monkeypatch):
    for i in range(2):
        assert ingest(dict(paper(), doi=f'10.1234/p{i}', primary_location={})) == 'published'
    with db.engine().begin() as conn:
        conn.execute(text('UPDATE achievement SET synthetic=0'))
        ids = list(map(str, conn.scalars(text('SELECT id FROM achievement ORDER BY id'))))
    monkeypatch.setattr(literature, 'documents', lambda doi: ('PMC888', [('方法', 'The rainfall was measured daily.')]))
    notes = [dict(index=str(i), quote='1', note='每天测量降水') for i in (1, 2)]
    data = dict(ids=ids, mode='compare', history=[dict(question='找论文', ids=ids)])
    a = ask(dict(content=json.dumps(dict(notes=notes, comparison='[1][2]均测量降水'))), **data).json()
    assert not a['limited'] and all(s['pmcid'] == 'PMC888' for s in a['sources'])
    monkeypatch.setattr(literature, 'documents', lambda doi: (_ for _ in ()).throw(ValueError()))
    assert ask(**data).json()['limited']


def test_cache_and_transient(monkeypatch):
    calls = []
    def fetch(*args):
        calls.append(1)
        if len(calls) == 1:
            raise HTTPException(503) from httpx.ConnectTimeout('timeout')
        return b'ok'
    monkeypatch.setattr(literature.fulltext, 'fetch', fetch)
    assert literature.download('test', 5) == b'ok' and len(calls) == 2
    monkeypatch.setattr(literature, 'pdf_rows', lambda doi: (doi, object()))
    first = literature.documents('10.3333/cache', True)
    assert first is literature.documents('10.3333/cache', True)
    assert first is not literature.documents('10.3333/other', True)


@pytest.mark.parametrize('bad', ['01', '1.0', '１', '-1', '1a', '6', True])
def test_index_is_strict(bad):
    from app.assistant import Note
    with pytest.raises(ValueError):
        Note(index=bad, quote='data', note='数据')


def test_no_retry_rate_limit(monkeypatch):
    calls = []
    def limited(*args):
        calls.append(1)
        raise HTTPException(503) from httpx.HTTPStatusError(
            '限流', request=httpx.Request('GET', 'https://example.org'), response=httpx.Response(429))
    monkeypatch.setattr(literature.fulltext, 'fetch', limited)
    with pytest.raises(HTTPException):
        literature.download('test', 100)
    assert calls == [1]


def test_cache_expires_and_does_not_store_failures(monkeypatch):
    ticks = [0]
    monkeypatch.setattr(literature, 'time', type('Clock', (), {'monotonic': lambda: ticks[0]}))
    attempts = []
    def pdf(doi):
        attempts.append(doi)
        if len(attempts) == 1:
            raise ValueError()
        return doi, [('第一页', '原文')]
    monkeypatch.setattr(literature, 'pdf_rows', pdf)
    with pytest.raises(ValueError):
        literature.documents('10.1111/expires', True)
    for ticks[0] in (1, 2, 901):
        literature.documents('10.1111/expires', True)
    assert len(attempts) == 3


@pytest.mark.parametrize('url', ['mysql+pymysql://example.org/aasp_test_demo',
                                 'mysql+pymysql://127.0.0.1/aasp',
                                 'mysql+pymysql://127.0.0.1/aasp_test_demo?host=example.org'])
def test_local_only(monkeypatch, url):
    monkeypatch.setenv('DATABASE_URL', url)
    with pytest.raises(ValueError, match='隔离测试库'):
        backfill([], True)
