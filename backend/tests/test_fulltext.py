import json
from contextlib import contextmanager

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app import db, fulltext as ft
from test_public_chain import ingest, work_fixture


def test_old_paper_and_revocation(client, fresh_mysql, work, monkeypatch):
    work['doi'] = '10.1371/journal.pone.0359859'
    assert ingest(work) == 'published'
    key = client.get('/api/achievements', params={'q':work['title']}).json()['items'][0]['id']
    path = f'/api/achievements/{key}/fulltext'
    link = 'https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0359859&type=printable'

    def fetch(url, limit, pdf=False):
        if pdf:
            assert url == link
            return b'%PDF-1.7\n%%EOF'
        if url.endswith('/fullTextXML'):
            return b'<article><body><sec><title>Results</title><p>Hello <b>reader</b>.</p></sec></body></article>'
        return json.dumps(dict(doi='https://doi.org/' + work['doi'], ids={'pmcid':'https://example.org/PMC123'},
                               locations=[dict(is_oa=True, pdf_url=link, license='cc-by')])).encode()

    ft.locate.cache_clear()
    monkeypatch.setattr(ft, 'fetch', fetch)
    assert not client.get(path).json()['pdf']
    with db.engine().begin() as conn:
        conn.execute(text("UPDATE achievement SET synthetic=0 WHERE id=:id"),dict(id=key))
    assert client.get(path).json()['pdf']
    assert client.get(path+'/article').json()['sections'][-1] == ['text','Hello reader.']
    file = client.get(path+'/pdf')
    assert file.headers['content-type'] == 'application/pdf' and file.content.startswith(b'%PDF')
    with db.engine().begin() as conn:
        conn.execute(text("UPDATE data_source SET license_status='DENIED'"))
    for suffix in ('','/pdf','/article'):
        assert client.get(path+suffix).status_code == 404
    ft.locate.cache_clear()


def test_url_boundary_and_identifiers():
    for bad in ['file:///a', 'https://user@arxiv.org/a','https://arxiv.org.example.org/', 'https://arxiv.org:8080/']:
        assert not ft.safe_url(bad, True)
    assert ft.identifier({}) is None
    assert ft.identifier({'source_identifiers':['https://openalex.org/W42']}) == 'https://openalex.org/W42'
    assert ft.locate('https://doi.org/10.48550/arxiv.0806.0327',0)[0].source == 'https://arxiv.org/pdf/0806.0327'
    with pytest.raises(ValueError):
        ft.parse_article(b'<!ENTITY example>')


def test_file_checks(monkeypatch):
    data = b'html'
    @contextmanager
    def respond(self, method, url, **kw):
        yield httpx.Response(200, request=httpx.Request(method,url),content=data)
    monkeypatch.setattr(httpx.Client,'stream',respond)
    url = 'https://arxiv.org/pdf/0806.0327'
    with pytest.raises(HTTPException):
        ft.fetch(url,100,True)
    data = b'%PDF-1.4\n%%EOF'
    with pytest.raises(HTTPException):
        ft.fetch(url,4,True)
    assert ft.fetch(url,100,True) == data
