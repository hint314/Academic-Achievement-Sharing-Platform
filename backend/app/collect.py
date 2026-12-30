"""Small, rate-limited OpenAlex metadata import with immutable raw evidence."""
import hashlib
import json
import os
import uuid
import sys
import re
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import insert, select, update

from . import matching, quality
from .db import ROOT, engine, load_environment, tables
from .quality_reconcile import import_issues
from .search_delta import index_new_record

TAXONOMY_VERSION = 'openalex-import-v1'
SOURCES = {
    'openalex': {'name': 'OpenAlex', 'prefix': 'https://openalex.org/W', 'rule': 'openalex-import-v2',
                 'url': 'https://api.openalex.org/works', 'license_reference': 'https://help.openalex.org/data/'},
    'dblp': {'name': 'DBLP', 'prefix': 'https://dblp.org/rec/', 'rule': 'dblp-import-v2',
             'url': 'https://dblp.org/search/publ/api', 'license_reference': 'https://dblp.org/db/about/copyright.html'},
}
TYPE_FIELDS = 'id,doi,title,publication_year,publication_date,type,authorships,primary_topic,open_access,primary_location,abstract_inverted_index'


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def network_proxy():
    configured = os.getenv('AASP_HTTP_PROXY')
    if configured:
        return configured
    if sys.platform == 'win32':
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Internet Settings') as key:
            try:
                if winreg.QueryValueEx(key, 'ProxyEnable')[0]:
                    value = winreg.QueryValueEx(key, 'ProxyServer')[0]
                    if ';' not in value and '=' not in value:
                        return value if '://' in value else 'http://' + value
            except FileNotFoundError:
                pass
    return None


def fetch_openalex(query: str, limit: int, work_ids=None):
    load_environment()
    if not query.strip() or len(query) > 200 or not 1 <= limit <= 25:
        raise ValueError('A non-empty query and a sample size of 1–25 are required')
    headers = {'User-Agent': 'AASP-course-project/0.1 (metadata-only; bounded sample)'}
    if os.getenv('OPENALEX_API_KEY'):
        headers['Authorization'] = 'Bearer ' + os.environ['OPENALEX_API_KEY']
    with httpx.Client(proxy=network_proxy(), timeout=30, headers=headers) as client:
        if work_ids:
            if len(work_ids) > 25 or any(not re.fullmatch(r'W[0-9]+', value) for value in work_ids):
                raise ValueError('OpenAlex IDs must look like W2741809807; at most 25 per sample')
            works = []
            for position, identity in enumerate(work_ids):
                if position:
                    time.sleep(2)
                response = client.get('https://api.openalex.org/works/' + identity)
                response.raise_for_status()
                record = response.json()
                works.append({key: record.get(key) for key in TYPE_FIELDS.split(',')})
            return works
        response = client.get('https://api.openalex.org/works', params={
            'search': query, 'per_page': limit, 'select': TYPE_FIELDS,
        })
        # 保留 HTTP 响应，供执行器按 Retry-After 限制同来源的后续请求。
        response.raise_for_status()
        if 'json' not in response.headers.get('content-type', ''):
            raise RuntimeError('OpenAlex returned a non-JSON response')
        return response.json()['results']


def fetch_dblp(query: str, limit: int):
    load_environment()
    if not query.strip() or len(query) > 200 or not 1 <= limit <= 25:
        raise ValueError('A non-empty query and a sample size of 1–25 are required')
    with httpx.Client(proxy=network_proxy(), timeout=30, headers={'User-Agent': 'AASP-course-project/0.1'}) as client:
        response = client.get(SOURCES['dblp']['url'], params={'q': query, 'h': limit, 'format': 'json'})
        response.raise_for_status()
        if 'json' not in response.headers.get('content-type', ''):
            raise RuntimeError('DBLP requires interactive verification on this network. Use its official dataset or another permitted source.')
        hits = response.json()['result']['hits'].get('hit', [])
    if isinstance(hits, dict):
        hits = [hits]
    works = []
    for hit in hits:
        info = hit['info']
        authors = (info.get('authors') or {}).get('author', [])
        if isinstance(authors, (dict, str)):
            authors = [authors]
        authorships = []
        for author in authors:
            if isinstance(author, str):
                authorships.append({'author': {'display_name': author}, 'institutions': []})
            else:
                pid = author.get('@pid')
                authorships.append({'author': {'id': 'https://dblp.org/pid/' + pid if pid else None,
                                               'display_name': author.get('text', '')}, 'institutions': []})
        kind = info.get('type', '')
        normalized_type = {'Journal Articles': 'article', 'Conference and Workshop Papers': 'proceedings-article',
                           'Informal Publications': 'preprint', 'Parts in Books or Collections': 'book-chapter'}.get(kind, 'unknown')
        works.append({
            'id': 'https://dblp.org/rec/' + info['key'], 'title': info.get('title'),
            'publication_year': int(info['year']) if info.get('year', '').isdigit() else None,
            'type': normalized_type, 'doi': info.get('doi'), 'authorships': authorships,
            'primary_location': {'source': {'display_name': info.get('venue')}},
            '_raw_record': hit,
        })
    return works


def ensure_context(db, t, source_key='openalex'):
    config = SOURCES[source_key]
    account = t['account']
    system = db.execute(select(account.c.id).where(account.c.login_name == 'system-import')).scalar()
    if not system:
        system = db.execute(insert(account).values(login_name='system-import', role='ADMIN', active=False)).inserted_primary_key[0]
    source = t['data_source']
    source_id = db.execute(select(source.c.id).where(source.c.name == config['name'])).scalar()
    if not source_id:
        source_id = db.execute(insert(source).values(
            name=config['name'], license_status='APPROVED',
            access_policy={'license': 'CC0 metadata', 'reference': config['license_reference'],
                           'request_interval_seconds': 2, 'scope': 'public metadata only'},
            entry_url=config['url'], config_version=config['rule'],
        )).inserted_primary_key[0]
    policy = db.execute(select(source.c.enabled, source.c.license_status).where(source.c.id == source_id)).one()
    if not policy.enabled or policy.license_status != 'APPROVED':
        raise RuntimeError('The source is disabled or its metadata license is not approved')
    return system, source_id


def field_for_work(db, t, work, source_key='openalex'):
    if source_key == 'dblp':
        field = t['research_field']
        current = db.execute(select(field.c.id).where(field.c.code == 'DBLP:CS', field.c.taxonomy_version == 'dblp-source-scope-v1')).scalar()
        if not current:
            current = db.execute(insert(field).values(code='DBLP:CS', name='计算机科学（DBLP收录范围）',
                                                      taxonomy_version='dblp-source-scope-v1')).inserted_primary_key[0]
        return current
    topic = work.get('primary_topic')
    if not topic or not topic.get('id'):
        return None
    parent = None
    for part in (topic.get('domain'), topic.get('field'), topic.get('subfield'), topic):
        if not part or not part.get('id'):
            continue
        code = 'OA:' + part['id'].rsplit('/', 1)[-1]
        existing = db.execute(select(t['research_field'].c.id).where(
            t['research_field'].c.code == code, t['research_field'].c.taxonomy_version == TAXONOMY_VERSION
        )).scalar()
        if not existing:
            existing = db.execute(insert(t['research_field']).values(
                code=code, name=part['display_name'], parent_id=parent, taxonomy_version=TAXONOMY_VERSION,
            )).inserted_primary_key[0]
        parent = existing
    return parent


def save_authors(db, t, achievement_id, source_id, authorships, source_key='openalex'):
    for position, authorship in enumerate(authorships, 1):
        author = authorship.get('author') or {}
        if not author.get('id') or not author.get('display_name'):
            continue
        identifiers = t['scholar_identifier']
        scholar_id = db.execute(select(identifiers.c.scholar_id).where(
            identifiers.c.source_id == source_id, identifiers.c.external_id == author['id'],
        )).scalar()
        if not scholar_id:
            # Source identifiers establish this source's person identity; a name alone never merges people.
            scholar_id = db.execute(insert(t['scholar']).values(
                name=author['display_name'], source_names=[author['display_name']],
            )).inserted_primary_key[0]
            db.execute(insert(identifiers).values(source_id=source_id, external_id=author['id'], scholar_id=scholar_id))
            db.execute(insert(t['scholar_portal']).values(scholar_id=scholar_id))
        existing = db.execute(select(t['achievement_scholar'].c.id).where(
            t['achievement_scholar'].c.achievement_id == achievement_id,
            t['achievement_scholar'].c.scholar_id == scholar_id,
            t['achievement_scholar'].c.relation_role == 'AUTHOR',
        )).scalar()
        if existing:
            continue
        relation_id = db.execute(insert(t['achievement_scholar']).values(
            achievement_id=achievement_id, scholar_id=scholar_id, relation_role='AUTHOR',
            author_order=position, raw_name=author['display_name'],
            is_corresponding_author=bool(authorship.get('is_corresponding')),
            evidence_source={'source': SOURCES[source_key]['name'], 'author_id': author['id']},
        )).inserted_primary_key[0]
        # 同一作者可能重复列出一个机构，按库内机构编号去重，保留其他作者的关联。
        linked = set()
        for institution in authorship.get('institutions') or []:
            if not institution.get('id') or not institution.get('display_name'):
                continue
            inst_id = db.execute(select(t['institution'].c.id).where(
                t['institution'].c.external_key == institution['id']
            )).scalar()
            if not inst_id:
                inst_id = db.execute(insert(t['institution']).values(
                    name=institution['display_name'], external_key=institution['id'],
                    country_region=institution.get('country_code'), institution_type=institution.get('type'),
                )).inserted_primary_key[0]
            if inst_id in linked:
                continue
            linked.add(inst_id)
            db.execute(insert(t['contribution_institution']).values(
                contribution_id=relation_id, institution_id=inst_id, original_name=institution['display_name'],
            ))


def raw_evidence(work):
    payload = json.dumps(work.get('_raw_record', work), ensure_ascii=False, sort_keys=True)
    return payload, hashlib.sha256(payload.encode('utf-8')).hexdigest()


def open_abstract(work):
    """只发布明确许可的完整摘要；位置有空洞或冲突时保留题录。"""
    location = work.get('primary_location') or {}
    if not isinstance(location, dict) or location.get('license') not in ('cc-by', 'cc0'):
        return None
    index = work.get('abstract_inverted_index')
    if not isinstance(index, dict) or not 0 < len(index) <= 3000:
        return None
    words = {}
    size = 0
    for word, positions in index.items():
        if not isinstance(word, str) or not word.strip() or not isinstance(positions, list) or not positions:
            return None
        for pos in positions:
            if type(pos) is not int or pos < 0 or pos >= 3000 or pos in words:
                return None
            size += len(word) + 1
            if size > 6001:
                return None
            words[pos] = word
    if max(words) != len(words) - 1:
        return None
    text = ' '.join(words[i] for i in range(len(words)))
    if re.search(r'@|https?://|[\x00-\x1f]|<[^>]+>', text, re.I):
        return None
    return text


def import_record(db, t, work, task_id, run_id, source_id, actor_id, source_key='openalex', *, synthetic=False):
    if not isinstance(work, dict):
        raise ValueError('论文记录应为对象')
    config = SOURCES[source_key]
    rule = config['rule']
    external_id = work.get('id')
    if not quality.valid_id(external_id, source_key):
        raise ValueError('Invalid source work identity')
    quality.validate_metadata(work)
    payload, digest = raw_evidence(work)
    raw_folder = ROOT.parent / 'runtime' / 'raw'
    raw_folder.mkdir(parents=True, exist_ok=True)
    raw_key = 'runtime/raw/' + digest + '.json'
    (raw_folder / (digest + '.json')).write_text(payload, encoding='utf-8')
    records = t['source_record']
    current = db.execute(select(records).where(records.c.source_id == source_id, records.c.external_id == external_id)).first()
    if current and current.content_hash == digest:
        # Repeated imports preserve existing results and relations, including later human corrections.
        return 'unchanged'
    # 摘要和原始证据使用原件，后续复核、入库和版本快照只使用清洗副本。
    year_only = work.get('publication_date') in (None, '')
    work, row = quality.clean_record(work, source_key, now().year)
    title = work['title'] or ''
    year = work['publication_year']
    problems = import_issues(row['issues'], year_only=year_only)
    record_values = dict(task_id=task_id, raw_object_key=raw_key, content_hash=digest,
                         license_version='CC0-1.0', rule_version=rule, source_url=external_id,
                         last_ingested_at=now())
    if current:
        raw_id = current.id
        db.execute(update(records).where(records.c.id == raw_id).values(**record_values))
    else:
        raw_id = db.execute(insert(records).values(source_id=source_id, external_id=external_id, **record_values)).inserted_primary_key[0]
    revision = db.execute(insert(t['source_record_revision']).values(
        source_record_id=raw_id, task_id=task_id, run_id=run_id, content_hash=digest,
        raw_object_key=raw_key, license_version='CC0-1.0',
    )).inserted_primary_key[0]
    if current:
        problems.append('SOURCE_CHANGED_REVIEW_REQUIRED')
    if problems:
        db.execute(insert(t['etl_record_result']).values(
            source_revision_id=revision, rule_version=rule, status='REVIEW_REQUIRED',
            normalized_payload={'title': title, 'year': year}, issues=problems,
        ))
        return 'review_required'
    doi = work['doi']
    achievements = t['achievement']
    authorships = work.get('authorships') or []
    names = [(a.get('author') or {}).get('display_name') for a in authorships]
    venue = (work.get('primary_location') or {}).get('source') or {}
    summary = open_abstract(work) if source_key == 'openalex' else None
    evidence = dict(title=title, year=year, key=doi, names=names,
                    venue=venue.get('display_name'), abstract=None)
    # 采集来源没有登记批次的人工核准，达到自动关联阈值也须由审核人确认。
    match = matching.paper_keys(db, achievements, {doi}).get(doi) if doi else None
    if match or (not doi and os.getenv('AASP_PAPER_MATCHING') == '1'):
        # 仅比较可用的摘要，不将来源全文复制到复核或公开字段。
        abstract = summary or work.get('abstract')
        facts = dict(evidence, abstract=abstract if isinstance(abstract, str) and len(abstract) <= 6000 else None)
        hit = matching.candidate(db, t, 'paper', facts, synthetic, exact_only=bool(doi))
        if hit:
            match = hit['target']
            evidence.update(hit, matching_rule='catalog-match-v2', policy='source_review')
        elif match:
            evidence.update(decision='review', conflicts=['同编号记录不可自动关联'], blocked=True)
    if match:
        db.execute(insert(t['etl_record_result']).values(
            source_revision_id=revision, rule_version=rule, status='REVIEW_REQUIRED',
            achievement_id=match, normalized_payload=evidence, issues=['CANDIDATE_DUPLICATE'],
        ))
        return 'review_required'
    field_id = field_for_work(db, t, work, source_key)
    details = {'doi': doi, 'source_identifiers': [external_id], 'journal_or_conference': venue.get('display_name'),
               'publication_date': work.get('publication_date'), 'publication_type': work.get('type')}
    achievement_id = db.execute(insert(achievements).values(
        title=title, achievement_type='paper', year=year, abstract_text=summary, type_details=details, canonical_key=doi,
        primary_field_id=field_id, publication_status='PUBLISHED', published_at=now(),
        source_author_names=names,
        open_access_status={True: 'OPEN', False: 'CLOSED'}.get((work.get('open_access') or {}).get('is_oa'), 'UNKNOWN'), synthetic=synthetic,
    )).inserted_primary_key[0]
    save_authors(db, t, achievement_id, source_id, authorships, source_key)
    db.execute(insert(t['achievement_source']).values(
        achievement_id=achievement_id, source_record_id=raw_id, match_method=config['name'].upper() + '_ID',
        source_values={'title': title, 'source_url': external_id},
    ))
    db.execute(insert(t['etl_record_result']).values(
        source_revision_id=revision, rule_version=rule, status='PASSED',
        normalized_payload={'title': title, 'year': year}, issues=[], achievement_id=achievement_id,
    ))
    db.execute(insert(t['achievement_revision']).values(
        achievement_id=achievement_id, aggregate_version=1,
        snapshot={'title': title, 'type_details': details, 'source_record_id': str(raw_id),
                  'source_revision_id': str(revision), 'authorships': authorships, 'primary_field_id': str(field_id)},
        reason=config['name'] + ' initial metadata import', rule_version=rule,
    ))
    db.execute(insert(t['outbox_event']).values(achievement_id=achievement_id, aggregate_version=1, event_type='UPSERT'))
    db.execute(insert(t['audit_log']).values(actor_id=actor_id, entity_type='achievement', entity_id=achievement_id,
                                           action='IMPORT', trace_id=run_id, details={'source_record_id': str(raw_id)}))
    index_new_record(db, t, achievement_id)
    return 'published'


def collect(query: str, limit: int, source_key='openalex', work_ids=None):
    t = tables()
    run_id = str(uuid.uuid4())
    with engine().begin() as db:
        actor_id, source_id = ensure_context(db, t, source_key)
        task_id = db.execute(insert(t['ingestion_task']).values(
            source_id=source_id, requested_by=actor_id, run_id=run_id, status='RUNNING',
            parameters={'query': query, 'limit': limit, 'work_ids': work_ids, 'rule_version': SOURCES[source_key]['rule']}, started_at=now(), heartbeat_at=now(),
        )).inserted_primary_key[0]
    progress = {'published': 0, 'review_required': 0, 'unchanged': 0}
    try:
        records = fetch_openalex(query, limit, work_ids) if source_key == 'openalex' else fetch_dblp(query, limit)
        for work in records:
            with engine().begin() as db:
                result = import_record(db, t, work, task_id, run_id, source_id, actor_id, source_key)
            progress[result] += 1
        with engine().begin() as db:
            db.execute(update(t['ingestion_task']).where(t['ingestion_task'].c.id == task_id).values(
                status='SUCCEEDED', progress=progress, checkpoint={'completed_sample': True},
                finished_at=now(), heartbeat_at=now(),
            ))
    except Exception:
        with engine().begin() as db:
            db.execute(update(t['ingestion_task']).where(t['ingestion_task'].c.id == task_id).values(
                status='FAILED', progress=progress, error_code='IMPORT_FAILED', finished_at=now(),
            ))
        raise
    return {'task_id': str(task_id), **progress}
