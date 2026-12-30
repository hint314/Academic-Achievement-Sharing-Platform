"""按已公开论文的标识解析开放版本。绝不接受客户端提供的下载地址。"""
import json
import re
import time
from functools import lru_cache
from threading import BoundedSemaphore
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree as ET

import httpx
from fastapi import APIRouter, HTTPException, Path, Response
from pydantic import BaseModel
from sqlalchemy import select

from . import contracts as c, db

SLOTS = BoundedSemaphore(4)
PDF_HOSTS = {
    'journals.plos.org', 'www.frontiersin.org', 'www.nature.com', 'link.springer.com',
    'www.mdpi.com', 'arxiv.org', 'aclanthology.org', 'openaccess.thecvf.com',
    'proceedings.mlr.press', 'www.jmlr.org', 'jmlr.org', 'elifesciences.org',
    'academic.oup.com', 'www.bmj.com', 'ieeexplore.ieee.org', 'www.science.org',
    'www.pnas.org', 'www.tandfonline.com', 'onlinelibrary.wiley.com',
}
EPMC = 'https://www.ebi.ac.uk/europepmc/webservices/rest/'


class FullText(BaseModel):
    pdf: bool
    source: str | None
    html: str | None
    license: str | None


class Article(BaseModel):
    sections: list[tuple[str, str]]
    source: str


def safe_url(url, restricted=False):
    if not isinstance(url, str) or len(url) > 2048 or re.search(r'[\s\\\x00-\x1f]', url):
        return None
    try:
        u = urlsplit(url)
        if u.scheme != 'https' or u.username is not None or not u.hostname or u.port not in (None, 443):
            return None
    except ValueError:
        return None
    if restricted and u.netloc.lower() not in PDF_HOSTS:
        return None
    return url


def fetch(url, limit, pdf=False):
    start = time.monotonic()
    if not SLOTS.acquire(timeout=1):
        raise HTTPException(503, '全文服务繁忙，请稍后再试')
    try:
        with httpx.Client(timeout=httpx.Timeout(18, connect=6), trust_env=False) as client:
            for _ in range(4):
                if pdf and not safe_url(url, True):
                    raise ValueError()
                with client.stream('GET', url, headers={'Accept-Encoding': 'identity'}) as r:
                    if pdf and r.is_redirect and r.next_request:
                        url = str(r.next_request.url)
                        continue
                    r.raise_for_status()
                    if int(r.headers.get('content-length', '0')) > limit:
                        raise ValueError()
                    data = bytearray()
                    for chunk in r.iter_bytes(65536):
                        if len(data) + len(chunk) > limit or time.monotonic() - start > 45:
                            raise ValueError()
                        data.extend(chunk)
                    if pdf and (not data.startswith(b'%PDF-') or b'%%EOF' not in data[-2048:]):
                        raise ValueError()
                    return bytes(data)
        raise ValueError()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, '来源暂时不可用、格式不符或文件过大，请稍后重试或访问原站') from exc
    finally:
        SLOTS.release()


def identifier(details):
    doi = str(details.get('doi') or '').lower().strip()
    doi = re.sub(r'^https?://(?:dx\.)?doi\.org/', '', doi)
    if re.fullmatch(r'10\.\d{4,9}/[-._;()/:a-z0-9+]{1,230}', doi) and '..' not in doi:
        return 'https://doi.org/' + doi
    ids = details.get('source_identifiers')
    if isinstance(ids, list):
        return next((v for v in ids if isinstance(v, str) and re.fullmatch(r'https://openalex.org/W\d+', v)), None)


@lru_cache(maxsize=1024)
def locate(key, window):
    arxiv = re.fullmatch(r'https://doi\.org/10\.48550/arxiv\.([0-9]{4}\.[0-9]{4,5}(?:v[0-9]+)?)', key)
    if arxiv:
        return FullText(pdf=True, source='https://arxiv.org/pdf/' + arxiv[1],
                        html='https://arxiv.org/abs/' + arxiv[1], license=None), None
    url = 'https://api.openalex.org/works/' + quote(key, safe=':/') + '?select=id,doi,locations,ids'
    try:
        data = json.loads(fetch(url, 1500000))
        if not isinstance(data, dict) or key.lower() not in (str(data.get(k)).lower() for k in ('doi', 'id')):
            raise ValueError()
        locations = [loc for loc in data.get('locations') or [] if isinstance(loc, dict) and loc.get('is_oa') is True]
        pmc = re.search(r'/(?:PMC)?(\d+)/?$', str((data.get('ids') or {}).get('pmcid') or ''))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(503, '暂时无法核对开放版本') from None
    pdf = external = html = license_name = None
    for loc in locations:
        link = safe_url(loc.get('pdf_url'))
        landing = safe_url(loc.get('landing_page_url'))
        if landing and not landing.startswith('https://doi.org/'):
            html = html or landing
        if not link:
            continue
        external = external or link
        license_id = str(loc.get('license') or '').lower()
        if not pdf and safe_url(link, True) and (license_id in ('cc0', 'cc-by', 'cc-by-sa', 'public-domain')
                                               or urlsplit(link).hostname == 'arxiv.org'):
            pdf = link
            license_name = license_id or None
    pmcid = 'PMC' + pmc[1] if pmc and locations else None
    if pmcid:
        html = 'https://europepmc.org/articles/' + pmcid
    return FullText(pdf=bool(pdf), source=pdf or external, html=html, license=license_name), pmcid


def parse_article(raw):
    if b'<!ENTITY' in raw.upper():
        raise ValueError()
    root = ET.fromstring(raw)
    body = root.find('body')
    if body is None:
        raise ValueError()
    blocks = []

    def walk(node):
        if node.tag in ('title', 'p', 'article-title', 'ref', 'tr', 'disp-formula'):
            value = ' '.join(''.join(node.itertext()).split())
            if value:
                blocks.append(('heading' if node.tag in ('title', 'article-title') else 'text', value))
        else:
            for child in node:
                walk(child)

    for path in ('front/article-meta/abstract', 'body', 'back'):
        for node in root.findall(path):
            walk(node)
    if not blocks:
        raise ValueError()
    return blocks


def reader_router(public_condition):
    router = APIRouter(prefix='/api/achievements')
    path = '/{paper_id}/fulltext'
    paper = Path(ge=1, le=2**64-1)

    def resolve(paper_id):
        t = db.tables()
        a = t['achievement'].c
        with db.engine().connect() as conn:
            row = conn.execute(select(a.type_details, a.synthetic).where(
                a.id == paper_id, a.achievement_type == 'paper', public_condition(t))).first()
        if row is None:
            raise HTTPException(404, '论文不存在或不可见')
        key = None if row.synthetic else identifier(row.type_details)
        if not key:
            return FullText(pdf=False, source=None, html=None, license=None), None
        return locate(key, int(time.time() // 900))

    @router.get(path, summary='查找开放全文', **c.contract(FullText, 404, 422, 503))
    def availability(paper_id: int = paper):
        return resolve(paper_id)[0]

    @router.get(path + '/article', summary='读取开放正文段落', **c.contract(Article, 404, 422, 503))
    def article(paper_id: int = paper):
        info, pmcid = resolve(paper_id)
        if not pmcid:
            raise HTTPException(404, '暂无开放正文')
        try:
            blocks = parse_article(fetch(EPMC + pmcid + '/fullTextXML', 6000000))
        except (ValueError, ET.ParseError, RecursionError):
            raise HTTPException(503, '正文解析失败，请访问原站') from None
        return Article(source=info.html, sections=blocks)

    spec = c.contract(bytes, 404, 422, 503)
    spec['responses'][200] = {'description': '已验证的开放 PDF，最大 24 MiB',
                              'content': {'application/pdf': {'schema': {'type': 'string', 'format': 'binary'}}}}

    @router.get(path + '/pdf', summary='获取开放 PDF', response_class=Response, **spec)
    def download(paper_id: int = paper):
        info, _ = resolve(paper_id)
        if not info.pdf:
            raise HTTPException(404, '暂无可在站内阅读的 PDF')
        data = fetch(info.source, 24 * 1024 * 1024, pdf=True)
        return Response(data, media_type='application/pdf', headers={
            'Content-Disposition': f'attachment; filename="AASP-{paper_id}.pdf"',
            'Cache-Control': 'private, no-store', 'Content-Security-Policy': 'sandbox',
        })

    return router
