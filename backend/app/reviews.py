"""管理员处理候选重复与来源变更的独立复核模块。"""
import hashlib
import json
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError, OperationalError

from . import auth
from . import contracts as c
from .db import connection, engine, tables

Identifier = Annotated[str, Field(pattern=r'^[1-9][0-9]{0,18}$')]
CommandKey = Annotated[str, Field(min_length=8, max_length=100, pattern=r'^[A-Za-z0-9_-]+$')]
ReviewStatus = Literal['REVIEW_REQUIRED', 'PASSED', 'REJECTED']
ReviewKind = Literal['CANDIDATE_DUPLICATE', 'SOURCE_CHANGE']
router = APIRouter(prefix='/api/admin', dependencies=[
    Depends(auth.browser_write_protection), Depends(auth.require_admin),
])


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class ReviewAction(Input):
    command_key: CommandKey
    expected_version: Identifier
    action: Literal['approve', 'reject']
    reason: str = Field(min_length=4, max_length=1000)


class ReviewReceipt(BaseModel):
    id: Identifier
    status: Literal['PASSED', 'REJECTED']
    version: Identifier


class AchievementSnapshot(BaseModel):
    id: Identifier
    title: str
    year: int | None
    achievement_type: c.AchievementType
    publication_status: Literal['DRAFT', 'REVIEW_REQUIRED', 'PUBLISHED', 'WITHDRAWN']
    version: Identifier
    updated_at: str


class ReviewDetail(BaseModel):
    id: Identifier
    status: ReviewStatus
    version: Identifier
    kind: ReviewKind
    issues: list[str]
    proposed: dict[str, object]
    current: AchievementSnapshot | None
    source_id: Identifier
    source_name: str
    source_external_id: str
    source_url: str | None
    source_revision_id: Identifier
    created_at: str
    reviewed_by: str | None
    reviewed_at: str | None
    review_reason: str | None
    approvable: bool
    blocking_reasons: list[str]
    protected_fields: list[str]


class ReviewPage(BaseModel):
    items: list[ReviewDetail]
    total: int
    page: int
    page_size: int


def contract(model, *errors, write=False):
    return dict(response_model=model, **c.contract(model, 403, *errors, access='管理员', write=write))


@contextmanager
def mutation():
    try:
        with engine().begin() as db:
            yield db
    except (IntegrityError, OperationalError) as error:
        if error.orig.args[0] in (1062, 1205, 1213):
            raise HTTPException(409, '并发操作发生冲突，请刷新后重试') from None
        raise


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def stamp(value):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def kind_for(issues):
    """只接收去重与来源变更责任，不接管标题、年份等清洗问题。"""
    if not isinstance(issues, list):
        return None
    if 'CANDIDATE_DUPLICATE' in issues:
        return 'CANDIDATE_DUPLICATE'
    if 'SOURCE_CHANGED_REVIEW_REQUIRED' in issues:
        return 'SOURCE_CHANGE'
    return None


def proposal_blockers(payload):
    problems = []
    title = payload.get('title') if isinstance(payload, dict) else None
    year = payload.get('year') if isinstance(payload, dict) else None
    if not isinstance(title, str) or not 2 <= len(title.strip()) <= 500:
        problems.append('PROPOSAL_INVALID')
    if year is not None and (
        isinstance(year, bool) or not isinstance(year, int)
        or not 1900 <= year <= now().year + 1
    ):
        problems.append('PROPOSAL_INVALID')
    return problems


def protected_fields(value):
    """兼容记录的列表、对象或文本形式，只保护明确列出的规范字段。"""
    if isinstance(value, dict):
        return {str(key) for key, enabled in value.items() if enabled}
    if isinstance(value, list):
        return {str(item) for item in value}
    if isinstance(value, str):
        return {value}
    return set()


def review_statement(t):
    etl, revision, raw, source = (
        t[name] for name in ('etl_record_result', 'source_record_revision', 'source_record', 'data_source')
    )
    mapping, achievement, account = t['achievement_source'], t['achievement'], t['account']
    target_id = func.coalesce(etl.c.achievement_id, mapping.c.achievement_id)
    return (
        select(
            etl.c.id.label('id'), etl.c.status.label('status'), etl.c.version.label('version'),
            etl.c.issues.label('issues'), etl.c.normalized_payload.label('normalized_payload'),
            etl.c.review_reason.label('review_reason'), etl.c.reviewed_at.label('reviewed_at'),
            etl.c.created_at.label('created_at'), revision.c.id.label('source_revision_id'),
            revision.c.content_hash.label('revision_hash'), raw.c.id.label('source_record_id'),
            raw.c.content_hash.label('raw_hash'), raw.c.external_id.label('source_external_id'),
            raw.c.source_url.label('source_url'), source.c.id.label('source_id'),
            source.c.name.label('source_name'), source.c.enabled.label('source_enabled'),
            source.c.license_status.label('license_status'),
            mapping.c.achievement_id.label('mapped_achievement_id'),
            target_id.label('target_id'), achievement.c.title.label('current_title'),
            achievement.c.year.label('current_year'),
            achievement.c.achievement_type.label('current_achievement_type'),
            achievement.c.publication_status.label('current_status'),
            achievement.c.version.label('current_version'),
            achievement.c.updated_at.label('current_updated_at'),
            achievement.c.merged_into_id.label('current_merged_into_id'),
            achievement.c.manual_protections.label('current_manual_protections'),
            account.c.login_name.label('reviewed_by'),
        )
        .select_from(etl.join(revision, revision.c.id == etl.c.source_revision_id)
                     .join(raw, raw.c.id == revision.c.source_record_id)
                     .join(source, source.c.id == raw.c.source_id))
        .outerjoin(mapping, mapping.c.source_record_id == raw.c.id)
        .outerjoin(achievement, achievement.c.id == target_id)
        .outerjoin(account, account.c.id == etl.c.reviewed_by)
    )


def blockers_for(row, kind=None):
    problems = []
    if row.status != 'REVIEW_REQUIRED':
        problems.append('ALREADY_DECIDED')
    if kind is None:
        return problems + ['UNSUPPORTED_REVIEW']
    if row.revision_hash != row.raw_hash:
        problems.append('REVIEW_STALE')
    if not row.source_enabled or row.license_status != 'APPROVED':
        problems.append('SOURCE_NOT_APPROVED')
    if row.target_id is None:
        problems.append('TARGET_MISSING')
    if row.current_merged_into_id is not None:
        problems.append('TARGET_MERGED')
    if kind == 'CANDIDATE_DUPLICATE' and (row.normalized_payload or {}).get('blocked'):
        problems.append('MAPPING_CONFLICT')
    if (kind == 'CANDIDATE_DUPLICATE' and row.mapped_achievement_id is not None
            and row.mapped_achievement_id != row.target_id):
        problems.append('MAPPING_CONFLICT')
    if kind == 'SOURCE_CHANGE':
        # 清洗可能已将非法年份置空，不能仅凭清洗后的标题和年份放行。
        if set(row.issues) & {'YEAR_INVALID', 'DATE_INVALID', 'URL_INVALID', 'SENSITIVE_FIELD'}:
            problems.append('PROPOSAL_INVALID')
        problems.extend(proposal_blockers(row.normalized_payload))
    # 保持稳定输出顺序，避免客户端文案随集合顺序变化。
    return list(dict.fromkeys(problems))


def current_view(row):
    if row.target_id is None:
        return None
    return {
        'id': str(row.target_id), 'title': row.current_title, 'year': row.current_year,
        'achievement_type': row.current_achievement_type,
        'publication_status': row.current_status, 'version': str(row.current_version),
        'updated_at': stamp(row.current_updated_at),
    }


def detail_view(row):
    kind = kind_for(row.issues)
    if kind is None:
        raise HTTPException(404, '复核记录不存在或不属于去重与来源复核范围')
    blockers = blockers_for(row, kind)
    proposed = row.normalized_payload if isinstance(row.normalized_payload, dict) else {}
    return {
        'id': str(row.id), 'status': row.status, 'version': str(row.version), 'kind': kind,
        'issues': row.issues if isinstance(row.issues, list) else [],
        'proposed': proposed, 'current': current_view(row),
        'source_id': str(row.source_id), 'source_name': row.source_name,
        'source_external_id': row.source_external_id,
        'source_url': row.source_url if (row.source_url or '').startswith('https://') else None,
        'source_revision_id': str(row.source_revision_id), 'created_at': stamp(row.created_at),
        'reviewed_by': row.reviewed_by, 'reviewed_at': stamp(row.reviewed_at),
        'review_reason': row.review_reason,
        'approvable': row.status == 'REVIEW_REQUIRED' and not blockers,
        'blocking_reasons': blockers,
        'protected_fields': sorted(protected_fields(row.current_manual_protections))
        if row.target_id is not None else [],
    }


def find_row(db, review_id):
    t = tables()
    row = db.execute(review_statement(t).where(t['etl_record_result'].c.id == review_id)).first()
    if not row or kind_for(row.issues) is None:
        raise HTTPException(404, '复核记录不存在或不属于去重与来源复核范围')
    return row


@router.get('/reviews', summary='管理员去重与来源复核队列',
            **contract(ReviewPage, 422))
def review_list(
    status: ReviewStatus | None = None,
    kind: ReviewKind | None = None,
    page: int = Query(1, ge=1, le=10000),
    page_size: int = Query(20, ge=1, le=100),
    db=Depends(connection),
):
    t = tables()
    etl = t['etl_record_result']
    # 与 kind_for 的优先级一致，同时携带两个标记的记录只算一次。
    duplicate = func.json_contains(etl.c.issues, json.dumps('CANDIDATE_DUPLICATE')) == 1
    changed = func.json_contains(etl.c.issues, json.dumps('SOURCE_CHANGED_REVIEW_REQUIRED')) == 1
    condition = {'CANDIDATE_DUPLICATE': duplicate, 'SOURCE_CHANGE': changed & ~duplicate,
                 None: duplicate | changed}[kind]
    condition &= func.json_type(etl.c.issues) == 'ARRAY'
    if status:
        condition &= etl.c.status == status
    total = db.scalar(select(func.count()).select_from(etl).where(condition))
    ids = (select(etl.c.id).where(condition).order_by(etl.c.created_at.desc(), etl.c.id.desc())
           .offset((page-1)*page_size).limit(page_size).subquery())
    statement = review_statement(t).join(ids, ids.c.id == etl.c.id).order_by(
        etl.c.created_at.desc(), etl.c.id.desc())
    return dict(items=[detail_view(row) for row in db.execute(statement)], total=total,
                page=page, page_size=page_size)


@router.get('/reviews/{review_id}', summary='查看复核记录与当前规范成果',
            **contract(ReviewDetail, 404, 422))
def review_detail(review_id: int, db=Depends(connection)):
    return detail_view(find_row(db, review_id))


def fingerprint(payload):
    value = payload.model_dump(mode='json')
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def receipt(review_id, status, version):
    return {'id': str(review_id), 'status': status, 'version': str(version)}


def audit(db, actor_id, review_id, action, **details):
    db.execute(insert(tables()['audit_log']).values(
        actor_id=actor_id, entity_type='etl_review', entity_id=review_id,
        action=action, trace_id=uuid.uuid4().hex, details=details,
    ))


def achievement_snapshot(db, t, achievement, source_revision_id):
    link = t['achievement_source']
    contributors, scholars, fields = (
        t[name] for name in ('achievement_scholar', 'scholar', 'achievement_field')
    )
    source_ids = db.execute(
        select(link.c.source_record_id).where(link.c.achievement_id == achievement.id)
        .order_by(link.c.source_record_id)
    ).scalars().all()
    field_ids = db.execute(
        select(fields.c.field_id).where(fields.c.achievement_id == achievement.id)
        .order_by(fields.c.field_id)
    ).scalars().all()
    contributor_rows = db.execute(
        select(contributors.c.scholar_id, contributors.c.raw_name, contributors.c.author_order)
        .select_from(contributors.join(scholars)).where(
            contributors.c.achievement_id == achievement.id
        )
        .order_by(
            contributors.c.author_order.is_(None), contributors.c.author_order, contributors.c.id
        )
    ).all()
    return {
        'title': achievement.title, 'achievement_type': achievement.achievement_type,
        'year': achievement.year, 'primary_field_id': (
            str(achievement.primary_field_id) if achievement.primary_field_id is not None else None
        ),
        'publication_status': achievement.publication_status, 'type_details': achievement.type_details,
        'source_record_ids': [str(value) for value in source_ids],
        'source_revision_id': str(source_revision_id), 'achievement_field_ids': [str(value) for value in field_ids],
        'authors': [
            {'scholar_id': str(row.scholar_id), 'raw_name': row.raw_name, 'order': row.author_order}
            for row in contributor_rows
        ],
    }


def approve_source_change(db, t, row, actor_id, payload):
    achievement = db.execute(select(t['achievement']).where(
        t['achievement'].c.id == row.target_id
    ).with_for_update()).one()
    if achievement.version != row.current_version:
        raise HTTPException(409, '目标成果已变化，请重新核对复核内容')
    protected = protected_fields(achievement.manual_protections)
    proposed = row.normalized_payload
    edits, changed = {}, []
    for field in ('title', 'year'):
        value = proposed[field]
        if field in protected or getattr(achievement, field) == value:
            continue
        edits[field] = value
        changed.append((field, getattr(achievement, field), value))
    if not edits:
        return achievement.version
    new_version = achievement.version + 1
    db.execute(update(t['achievement']).where(
        t['achievement'].c.id == achievement.id,
        t['achievement'].c.version == achievement.version,
    ).values(version=new_version, **edits))
    current = db.execute(select(t['achievement']).where(
        t['achievement'].c.id == achievement.id
    )).one()
    revision_id = db.execute(insert(t['achievement_revision']).values(
        achievement_id=achievement.id, aggregate_version=new_version,
        snapshot=achievement_snapshot(db, t, current, row.source_revision_id),
        actor_id=actor_id, reason='人工复核通过来源变更：' + payload.reason,
        rule_version='manual-review-v1',
    )).inserted_primary_key[0]
    for field, old_value, new_value in changed:
        db.execute(insert(t['update_record']).values(
            revision_id=revision_id, field_path=field, old_value=old_value, new_value=new_value,
            source_record_id=row.source_record_id, manual_override=True, target_type='achievement',
            target_id=achievement.id, actor_id=actor_id, rule_version='manual-review-v1',
        ))
    db.execute(insert(t['outbox_event']).values(
        achievement_id=achievement.id, aggregate_version=new_version, event_type='UPSERT',
    ))
    return new_version


def only_field_changes(db, t, achievement, proposal):
    # 普通来源的审核不依赖辅助领域。版本缺档或混入其他修订都保持冲突。
    previous = proposal.get('target_version')
    if proposal.get('policy') != 'source_review' or not str(previous).isascii() or not str(previous).isdigit():
        return False
    start = int(previous)
    if not 0 < start < achievement.version:
        return False
    revision = t['achievement_revision']
    versions = db.scalars(select(revision.c.aggregate_version).where(
        revision.c.achievement_id == achievement.id,
        revision.c.aggregate_version.between(start + 1, achievement.version),
        revision.c.rule_version == 'catalog-v1', revision.c.reason == '维护辅助领域',
    ).with_for_update()).all()
    return len(versions) == achievement.version - start


def approve_duplicate(db, t, row, actor_id, payload, *, automatic=False):
    achievement = db.execute(select(t['achievement']).where(
        t['achievement'].c.id == row.target_id
    ).with_for_update()).one()
    target_version = row.normalized_payload.get('target_version')
    if target_version and (achievement.publication_status != 'PUBLISHED' or achievement.merged_into_id or
                           (str(achievement.version) != target_version and
                            not only_field_changes(db, t, achievement, row.normalized_payload))):
        raise HTTPException(409, '候选成果已变化，请重新核对')
    rule = 'catalog-match-v2' if automatic else 'manual-review-v1'
    mapping = t['achievement_source']
    existing = db.execute(select(mapping).where(
        mapping.c.source_record_id == row.source_record_id
    )).first()
    if existing:
        if existing.achievement_id != achievement.id:
            raise HTTPException(409, '来源记录已关联其他成果，请重新核对')
        return achievement.version
    old_sources = db.execute(
        select(mapping.c.source_record_id).where(mapping.c.achievement_id == achievement.id)
    ).scalars().all()
    db.execute(insert(mapping).values(
        achievement_id=achievement.id, source_record_id=row.source_record_id,
        match_method='CATALOG_MATCH' if automatic else 'MANUAL_CANDIDATE_REVIEW',
        confidence=Decimal(str(row.normalized_payload['score'])) if automatic else Decimal('1.0000'),
        reviewed_by=None if automatic else actor_id, source_values=row.normalized_payload,
    ))
    new_sources = db.execute(
        select(mapping.c.source_record_id).where(mapping.c.achievement_id == achievement.id)
        .order_by(mapping.c.source_record_id)
    ).scalars().all()
    new_version = achievement.version + 1
    db.execute(update(t['achievement']).where(
        t['achievement'].c.id == achievement.id,
        t['achievement'].c.version == achievement.version,
    ).values(version=new_version))
    current = db.execute(select(t['achievement']).where(
        t['achievement'].c.id == achievement.id
    )).one()
    revision_id = db.execute(insert(t['achievement_revision']).values(
        achievement_id=achievement.id, aggregate_version=new_version,
        snapshot=achievement_snapshot(db, t, current, row.source_revision_id),
        actor_id=actor_id, reason='多字段匹配关联来源' if automatic else '人工复核确认重复来源：' + payload.reason,
        rule_version=rule,
    )).inserted_primary_key[0]
    db.execute(insert(t['update_record']).values(
        revision_id=revision_id, field_path='source_record_ids',
        old_value=[str(value) for value in old_sources],
        new_value=[str(value) for value in new_sources], source_record_id=row.source_record_id,
        manual_override=not automatic, target_type='achievement', target_id=achievement.id,
        actor_id=actor_id, rule_version=rule,
    ))
    db.execute(insert(t['outbox_event']).values(
        achievement_id=achievement.id, aggregate_version=new_version, event_type='UPSERT',
    ))
    return new_version


@router.post('/reviews/{review_id}/actions', summary='批准或驳回去重与来源复核',
             **contract(ReviewReceipt, 404, 409, 422, write=True))
def decide_review(review_id: int, payload: ReviewAction, actor=Depends(auth.require_csrf)):
    t = tables()
    with mutation() as db:
        etl = t['etl_record_result']
        locked = db.execute(select(etl).where(etl.c.id == review_id).with_for_update()).first()
        if not locked:
            raise HTTPException(404, '复核记录不存在')
        commands = t['review_command']
        previous = db.execute(select(commands).where(
            commands.c.review_id == review_id, commands.c.actor_id == actor.id,
            commands.c.command_key == payload.command_key,
        )).first()
        digest = fingerprint(payload)
        if previous:
            if previous.request_hash != digest:
                raise HTTPException(409, '操作标识已用于其他内容，请刷新后重试')
            return receipt(review_id, previous.result_status, previous.result_version)
        row = find_row(db, review_id)
        if locked.version != int(payload.expected_version) or locked.status != 'REVIEW_REQUIRED':
            raise HTTPException(409, '复核状态或版本已变化，请刷新后重试')
        result_status = 'REJECTED' if payload.action == 'reject' else 'PASSED'
        if payload.action == 'approve':
            kind = kind_for(row.issues)
            blockers = blockers_for(row, kind)
            if blockers:
                raise HTTPException(409, '当前复核项已不能批准，请重新核对来源与目标成果')
            if kind == 'SOURCE_CHANGE':
                approve_source_change(db, t, row, actor.id, payload)
            else:
                approve_duplicate(db, t, row, actor.id, payload)
        next_version = locked.version + 1
        db.execute(update(etl).where(
            etl.c.id == review_id, etl.c.version == locked.version
        ).values(
            status=result_status, version=next_version, reviewed_by=actor.id,
            review_reason=payload.reason, reviewed_at=now(),
        ))
        db.execute(insert(commands).values(
            review_id=review_id, actor_id=actor.id, command_key=payload.command_key,
            request_hash=digest, result_status=result_status, result_version=next_version,
        ))
        audit(
            db, actor.id, review_id, 'ETL_REVIEW_' + payload.action.upper(),
            kind=kind_for(row.issues), previous_status='REVIEW_REQUIRED',
            status=result_status, version=str(next_version), source_record_id=str(row.source_record_id),
        )
        return receipt(review_id, result_status, next_version)
