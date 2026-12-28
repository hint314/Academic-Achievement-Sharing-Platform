"""按获准来源导入公开元数据，禁止通过上传参数修改来源许可。"""
from collections import Counter
import hashlib
import json
import re
import uuid
from datetime import date
from types import SimpleNamespace
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, insert, select, update

from . import auth, collect, quality
from .catalog import Id, contract
from .claims import Input, audit, verified_mutation
from .db import connection, tables
from .matching import candidate, norm
from .identity_review import match_person, register_identity
from .reviews import approve_duplicate, now

RULE = 'catalog-match-v2'
ROLES = {'patent': 'INVENTOR', 'project': 'PROJECT_MEMBER', 'award': 'AWARD_RECIPIENT', 'paper': 'AUTHOR'}
router = APIRouter(prefix='/api/admin/catalog', dependencies=[
    Depends(auth.browser_write_protection), Depends(auth.require_admin)])


register_identity(router)


class Contributor(Input):
    name: str = Field(min_length=1, max_length=100)
    orcid: str | None = Field(None, pattern=r'^\d{4}-\d{4}-\d{4}-\d{3}[0-9X]$')
    public_domain: str | None = Field(None, max_length=200, pattern=r'^[a-z0-9-]+(\.[a-z0-9-]+)+$')
    institution: str | None = Field(None, min_length=1, max_length=200)


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal['patent', 'project', 'award', 'paper']
    external_id: str = Field(pattern=r'^[!-~]{1,255}$')
    title: str = Field(min_length=2, max_length=500)
    year: int = Field(ge=1900, le=date.today().year+1)
    url: str = Field(max_length=1500)
    number: str | None = Field(None, max_length=200)
    venue: str = Field(min_length=1, max_length=100)
    abstract: str | None = Field(None, max_length=6000)
    contributors: list[Contributor] = Field(default_factory=list, max_length=60)

    @model_validator(mode='after')
    def check_metadata(self):
        if not self.venue.strip():
            raise ValueError('必须提供来源或容器名称')
        key = self.key()
        if self.kind in ('patent', 'project') and not key:
            raise ValueError('专利和项目必须有公开编号')
        if not norm(quality.normalize_title(self.title)) or not 2 <= len(quality.normalize_title(self.title)) <= 500:
            raise ValueError('请填写有效题名')
        return self

    def key(self):
        value = (self.number or '').strip()
        if self.kind == 'paper':
            key = re.sub(r'^https?://(dx\.)?doi\.org/', '', value.lower())
            if key and not re.fullmatch(r'10\.[0-9]{4,9}/[!-~]+', key):
                raise ValueError('DOI 格式错误')
        else:
            key = re.sub(r'[\s./_-]', '', value).upper()
            if key and not re.fullmatch('[A-Z0-9]+', key):
                raise ValueError('编号含不支持的字符')
        return key or None


class Batch(Input):
    source_id: Id
    field_id: Id
    records: list[Entry] = Field(min_length=1, max_length=100)


def facts(entry):
    people = entry.contributors
    return dict(title=quality.normalize_title(entry.title), year=entry.year, key=entry.key(), venue=entry.venue,
                abstract=entry.abstract, names=[p.name for p in people],
                orcids={norm(p.name): p.orcid for p in people if p.orcid},
                institutions={norm(p.name): norm(p.institution) for p in people if p.institution})


def valid_orcid(value):
    # Contributor 已检查分段格式，校验位只能排除录入错误，不能证明身份。
    if not value or not value.isascii():
        return False
    digits = value.replace('-', '')
    total = 0
    for digit in digits[:-1]:
        total = (total + int(digit)) * 2
    return digits[-1] == '0123456789X'[(12 - total % 11) % 11]


def publish(db, t, entry, data, field, raw_id, revision, actor):
    kind = entry.kind
    details = dict(source_identifiers=[entry.external_id], registry_venue=entry.venue,
                   orcids=data['orcids'], institutions=data['institutions'])
    details.update({
        'patent': dict(patent_no=data['key'], country_region=entry.venue),
        'project': dict(approval_no=entry.number, funding_body=entry.venue),
        'award': dict(award_name=data['title'], award_year=entry.year, awarding_body=entry.venue,
                      certificate_or_notice_no=data['key']),
        'paper': dict(doi=data['key'], journal_or_conference=entry.venue),
    }[kind])
    key = db.execute(insert(t['achievement']).values(achievement_type=kind, title=data['title'],
        canonical_key=data['key'] if kind != 'award' else None, year=entry.year, abstract_text=entry.abstract, primary_field_id=field,
        type_details=details, publication_status='PUBLISHED', published_at=now(),
        source_author_names=data['names'])).inserted_primary_key[0]
    identifiers = Counter(p.orcid for p in entry.contributors if p.orcid)
    scholars = t['scholar']
    for order, person in enumerate(entry.contributors, 1):
        org = t['institution']
        orgs = db.scalars(select(org.c.id).where(org.c.name == person.institution,
                          org.c.active.is_(True)).limit(2)).all() if person.institution else []
        institution = orgs[0] if len(orgs) == 1 else None
        # 同一编号在一条成果中出现多次时不抢占归属，只保留原始证据。
        orcid = person.orcid if identifiers[person.orcid] == 1 and valid_orcid(person.orcid) else None
        existing = db.execute(select(scholars).where(scholars.c.orcid == orcid).with_for_update()).first() if orcid else None
        match = match_person(db, t, person, entry, field, institution, existing)
        if match and match['state'] == 'AUTO':
            scholar = match['candidate_id']
        else:
            scholar = db.execute(insert(scholars).values(name=person.name, institution_id=institution,
                                 orcid=orcid if existing is None else None,
                                 public_affiliation=person.institution)).inserted_primary_key[0]
            db.execute(insert(t['scholar_portal']).values(scholar_id=scholar, public=True))
        contribution = db.execute(insert(t['achievement_scholar']).values(achievement_id=key, scholar_id=scholar,
                   raw_name=person.name, author_order=order, relation_role=ROLES[kind], institution_id=institution,
                   evidence_source={'source_record_id': str(raw_id), 'orcid': person.orcid,
                                    'public_domain': person.public_domain})).inserted_primary_key[0]
        if match:
            identity_id = db.execute(insert(t['catalog_identity']).values(
                **match, contribution_id=contribution, original_id=scholar,
                source_record_id=raw_id)).inserted_primary_key[0]
            if match['state'] == 'AUTO':
                audit(db, actor, identity_id, 'IDENTITY_AUTO', entity_type='catalog_identity',
                      achievement_id=str(key), source_record_id=str(raw_id))
    db.execute(insert(t['achievement_source']).values(achievement_id=key, source_record_id=raw_id,
               match_method='REGISTRY_ID', source_values=data))
    db.execute(insert(t['achievement_revision']).values(achievement_id=key, aggregate_version=1,
               snapshot={**data, 'source_revision_id': str(revision), 'primary_field_id': str(field)},
               reason='分类元数据首次导入', actor_id=actor, rule_version=RULE))
    db.execute(insert(t['outbox_event']).values(achievement_id=key, aggregate_version=1, event_type='UPSERT'))
    return key


def import_one(db, t, entry, source, field, task, run, actor):
    records = t['source_record']
    try:
        url = urlsplit(entry.url)
    except ValueError:
        raise HTTPException(422, '无效的来源链接') from None
    if (not quality.valid_url(entry.url) or url.scheme != 'https' or not url.hostname or url.username is not None or url.password is not None
            or url.netloc.lower() != urlsplit(source.entry_url or '').netloc.lower()):
        raise HTTPException(422, '来源链接必须使用已登记站点的 HTTPS 地址')
    payload = json.dumps(entry.model_dump(), ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    existing = db.execute(select(records).where(records.c.source_id == source.id,
                          records.c.external_id == entry.external_id)).first()
    if existing:
        if digest != existing.content_hash:
            raise HTTPException(409, '来源编号已有不同内容，请先核查原始记录')
        return dict(status='unchanged', external_id=entry.external_id)
    data = facts(entry)
    hit = candidate(db, t, entry.kind, data, False)
    folder = collect.ROOT.parent / 'runtime' / 'raw'
    folder.mkdir(exist_ok=True, parents=True)
    (folder / (digest+'.json')).write_bytes(payload.encode())
    evidence = dict(task_id=task, raw_object_key='runtime/raw/'+digest+'.json',
                    content_hash=digest, license_version=source.config_version)
    raw_id = db.execute(insert(records).values(**evidence, source_id=source.id, external_id=entry.external_id,
                        rule_version=RULE, source_url=entry.url)).inserted_primary_key[0]
    revision = db.execute(insert(t['source_record_revision']).values(**evidence, source_record_id=raw_id,
                          run_id=run)).inserted_primary_key[0]
    if hit:
        key = hit['target']
        data.update(hit)
        if hit['decision'] == 'auto':
            row = SimpleNamespace(target_id=key, source_record_id=raw_id, normalized_payload=data,
                                  source_revision_id=revision)
            approve_duplicate(db, t, row, actor, None, automatic=True)
            status = 'linked'
        else:
            status = 'review_required'
    else:
        key = publish(db, t, entry, data, field, raw_id, revision, actor)
        status = 'published'
    pending = status == 'review_required'
    result = db.execute(insert(t['etl_record_result']).values(source_revision_id=revision, rule_version=RULE,
        normalized_payload=data, achievement_id=key, status='REVIEW_REQUIRED' if pending else 'PASSED',
        issues=['CANDIDATE_DUPLICATE'] if pending else [])).inserted_primary_key[0]
    audit(db, actor, key, 'REGISTRY_'+status.upper(), entity_type='achievement', source_record_id=str(raw_id))
    return dict(status=status, external_id=entry.external_id, achievement_id=str(key),
                review_id=str(result) if hit else None, score=data.get('score'))


@router.get('/sources', summary='已启用且许可通过的元数据来源', **contract(list[dict]))
def sources(db=Depends(connection)):
    s = tables()['data_source']
    return [dict(id=str(r.id), name=r.name, url=r.entry_url,
                 mapping=r.field_mapping if r.config_version.startswith('manual-v1-') else {})
            for r in db.execute(select(s).where(
        s.c.enabled.is_(True), s.c.license_status == 'APPROVED', s.c.entry_url.is_not(None)))]


@router.post('/import', summary='从核准来源批量导入成果元数据', **contract(list[dict], True))
def ingest_batch(batch: Batch, actor=Depends(auth.require_csrf)):
    t = tables()
    f, s = t['research_field'], t['data_source']
    with verified_mutation(actor) as db:
        source = db.execute(select(s).where(s.c.id == batch.source_id, s.c.enabled.is_(True),
                            s.c.license_status == 'APPROVED').with_for_update()).first()
        if not source:
            raise HTTPException(403, '来源未获准或已停用')
        if not db.scalar(select(f.c.id).where(f.c.id == batch.field_id, f.c.active.is_(True)).with_for_update()):
            raise HTTPException(404, '领域无效')
        run = str(uuid.uuid4())
        task = db.execute(insert(t['ingestion_task']).values(source_id=source.id, requested_by=actor.id,
            run_id=run, parameters={'mode': RULE, 'count': len(batch.records)}, status='RUNNING',
            started_at=now())).inserted_primary_key[0]
        results = [import_one(db, t, e, source, batch.field_id, task, run, actor.id) for e in batch.records]
        jobs = t['ingestion_task']
        counts = {k: sum(r['status'] == k for r in results)
                  for k in ('published', 'unchanged', 'review_required', 'linked')}
        db.execute(update(jobs).where(jobs.c.id == task).values(status='SUCCEEDED', finished_at=now(), progress=counts))
        return results

class ManualSource(Input):
    id: Id | None = None
    version: str | None = Field(None, max_length=60)
    name: str = Field(min_length=2, max_length=100)
    url: str = Field(max_length=1000)
    license_note: str = Field(min_length=5, max_length=500)
    license_status: Literal['PENDING', 'APPROVED', 'DENIED'] = 'PENDING'
    enabled: bool = False
    interval_minutes: int = Field(ge=1, le=525600)
    rate_limit: int = Field(ge=1, le=1000)
    mapping: dict[str, str] = Field(max_length=12)

    @model_validator(mode='after')
    def validate(self):
        if not quality.valid_url(self.url) or '?' in self.url or '#' in self.url:
            raise ValueError('需要无凭据、无查询参数的 HTTPS 入口')
        if any(not key or len(key) > 80 or value not in Entry.model_fields for key, value in self.mapping.items()):
            raise ValueError('字段映射需要合法的元数据字段')
        if len(set(self.mapping.values())) != len(self.mapping):
            raise ValueError('目标字段不能重复')
        if self.name.casefold() in {item['name'].casefold() for item in collect.SOURCES.values()}:
            raise ValueError('自动采集来源不能通过手工入口配置')
        return self


@router.get('/manual-sources', summary='管理员查看手工登记来源', **contract(list[ManualSource]))
def manual_sources(db=Depends(connection)):
    table = tables()['data_source']
    return [dict(id=r.id, version=r.config_version, name=r.name, url=r.entry_url,
                 license_note=r.access_policy['license_note'], license_status=r.license_status,
                 enabled=bool(r.enabled), interval_minutes=r.schedule['interval_minutes'],
                 rate_limit=r.access_policy['rate_limit'], mapping=r.field_mapping)
            for r in db.execute(select(table).where(table.c.config_version.like('manual-v1-%')).order_by(table.c.id))
            if r.access_policy.get('mode') == 'manual-v1']


@router.post('/manual-sources', summary='新增或修改手工登记来源', **contract(dict, True))
def save_manual_source(data: ManualSource, actor=Depends(auth.require_csrf)):
    table = tables()['data_source']
    version = 'manual-v1-' + uuid.uuid4().hex
    values = dict(name=data.name, entry_url=data.url, config_version=version, enabled=data.enabled,
                  license_status=data.license_status, field_mapping=data.mapping,
                  schedule={'interval_minutes': data.interval_minutes},
                  access_policy={'mode': 'manual-v1', 'rate_limit': data.rate_limit, 'license_note': data.license_note})
    with verified_mutation(actor) as db:
        if data.id is None:
            if data.version is not None:
                raise HTTPException(409, '新增来源不能带旧版本')
            if db.scalar(select(table.c.id).where(table.c.entry_url == data.url).limit(1).with_for_update()):
                raise HTTPException(409, '该入口已有配置，请核对原来源')
            key = db.execute(insert(table).values(**values)).inserted_primary_key[0]
        else:
            key = data.id
            old = db.execute(select(table).where(table.c.id == key).with_for_update()).first()
            if not old or old.access_policy.get('mode') != 'manual-v1' or not old.config_version.startswith('manual-v1-'):
                raise HTTPException(404, '手工来源不存在')
            if data.version != old.config_version or data.url != old.entry_url:
                raise HTTPException(409, '来源已变更或尝试替换入口，请重新读取或新增来源')
            db.execute(update(table).where(table.c.id == key).values(**values))
        audit(db, actor.id, key, 'MANUAL_SOURCE_SAVE', entity_type='data_source',
              version=version, enabled=data.enabled, license_status=data.license_status)
        return dict(id=str(key), version=version)


@router.get('/operations', summary='管理员读取任务、审核与索引积压', **contract(dict))
def operations(request: Request, db=Depends(connection)):
    t = tables()
    task, review, claim = (t[k].c for k in ('ingestion_task', 'etl_record_result', 'claim_application'))
    def count(condition):
        return db.scalar(select(func.count()).where(condition))
    finished = count(task.status.in_(['FAILED', 'SUCCEEDED']))
    failed = count(task.status == 'FAILED')
    stale = func.to_seconds(func.utc_timestamp()) - func.to_seconds(func.coalesce(task.heartbeat_at, task.started_at, task.created_at))
    lag = None
    if 'search_dirty' in t:
        dirty, works = t['search_dirty'], t['achievement']
        lag = db.scalar(select(func.max(func.to_seconds(func.utc_timestamp()) - func.to_seconds(works.c.updated_at)))
                        .select_from(dirty.join(works, dirty.c.id == works.c.id)))
    return dict(oldest_dirty_work_seconds=lag, finished=finished, failed=failed, failure_rate=failed / finished if finished else None,
                stale_tasks=count((task.status == 'RUNNING') & (stale > 300)),
                pending_reviews=count(review.status == 'REVIEW_REQUIRED'),
                pending_claims=count(claim.status.in_(['PENDING_VERIFICATION', 'PENDING_REVIEW'])),
                dirty_records=db.scalar(select(func.count()).select_from(t['search_dirty'])) if 'search_dirty' in t else None,
                server_errors=getattr(request.app.state, 'server_errors', 0))
