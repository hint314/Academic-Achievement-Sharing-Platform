"""管理员维护分类和成果的辅助领域。"""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import String, cast, delete, insert, select, update

from . import auth, contracts as c
from .claims import Input, audit, verified_mutation
from .db import connection, tables
from .reviews import achievement_snapshot
from .statistics import METRIC, VERSION, _usable_snapshot

public_router = APIRouter()
router = APIRouter(prefix='/api/admin/catalog', dependencies=[
    Depends(auth.browser_write_protection), Depends(auth.require_admin)])
Id = Annotated[int, Field(ge=1, le=2**64-1)]


class FieldEdit(Input):
    id: Id | None = None
    version: Id | None = None
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=100)
    parent_id: Id | None = None
    aliases: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(default_factory=list, max_length=20)


class Links(Input):
    version: Id
    field_ids: list[Id] = Field(max_length=20)


def contract(model, write=False):
    return c.contract(model, 404, 409, 422, access='管理员', write=write)


def field_view(row):
    return dict(id=str(row.id), version=str(row.edit_version), code=row.code, name=row.name,
                parent_id=str(row.parent_id) if row.parent_id else None, aliases=row.aliases or [],
                taxonomy=row.taxonomy_version)


@router.get('/fields', summary='按编码、名称或别名查找领域', **contract(list[dict]))
def fields(q: str = Query('', max_length=100), parent: Id | None = None, db=Depends(connection)):
    f = tables()['research_field']
    stmt = select(f).where(f.c.active.is_(True))
    if q.strip():
        term = q.strip()
        stmt = stmt.where(f.c.name.contains(term, autoescape=True) | f.c.code.contains(term, autoescape=True)
                          | cast(f.c.aliases, String).contains(term, autoescape=True))
    else:
        stmt = stmt.where(f.c.parent_id == parent)
    return [field_view(r) for r in db.execute(stmt.order_by(f.c.name, f.c.id).limit(100))]


@router.get('/fields/{key}/history', summary='查询最近的分类修改记录', **contract(list[dict]))
def history(key: Id, db=Depends(connection)):
    log = tables()['audit_log']
    rows = db.execute(select(log).where(log.c.entity_type == 'research_field', log.c.entity_id == key)
                      .order_by(log.c.id.desc()).limit(50))
    return [dict(actor=str(r.actor_id), time=r.created_at.isoformat()+'Z', **r.details) for r in rows]


@router.post('/fields', summary='新增或更新分类', **contract(dict, True))
def save_field(payload: FieldEdit, actor=Depends(auth.require_csrf)):
    f = tables()['research_field']
    values = payload.model_dump(exclude={'id', 'version'})
    values['aliases'] = list(dict.fromkeys(payload.aliases))
    with verified_mutation(actor) as db:
        def lock(key):
            row = db.execute(select(f).where(f.c.id == key, f.c.active.is_(True)).with_for_update()).first()
            if not row:
                raise HTTPException(404, '领域不存在或已停用')
            return row
        current = lock(payload.id) if payload.id else None
        if current and current.edit_version != payload.version:
            raise HTTPException(409, '领域已更新，请重新选择')
        if current and current.taxonomy_version != 'manual-v1' and current.code != payload.code:
            raise HTTPException(409, '采集来源编码不可改写')
        # 逐级锁定，避免两个并发移动分别通过检查后形成环。
        seen = {payload.id}
        parent = payload.parent_id
        while parent:
            if parent in seen:
                raise HTTPException(409, '不能将领域移到自身或其子领域下')
            seen.add(parent)
            parent = lock(parent).parent_id
        if current:
            key = current.id
            db.execute(update(f).where(f.c.id == key).values(**values, edit_version=current.edit_version+1))
        else:
            key = db.execute(insert(f).values(**values, taxonomy_version='manual-v1')).inserted_primary_key[0]
        result = field_view(lock(key))
        audit(db, actor.id, key, 'FIELD_EDIT', entity_type='research_field',
              before=field_view(current) if current else None, after=result)
        return result


def links(db, t, work):
    link = t['achievement_field']
    ids = db.scalars(select(link.c.field_id).where(link.c.achievement_id == work.id,
                     link.c.field_id != work.primary_field_id).order_by(link.c.field_id))
    return dict(title=work.title, primary=str(work.primary_field_id), version=str(work.version),
                field_ids=[str(i) for i in ids])


def work_row(db, t, key, lock=False):
    a = t['achievement']
    stmt = select(a).where(a.c.id == key, a.c.publication_status == 'PUBLISHED', a.c.merged_into_id.is_(None))
    row = db.execute(stmt.with_for_update() if lock else stmt).first()
    if not row:
        raise HTTPException(404, '未找到已发布成果')
    return row


@router.get('/works/{key}', summary='读取主领域与辅助领域', **contract(c.WorkLinks))
def get_links(key: Id, db=Depends(connection)):
    t = tables()
    work = work_row(db, t, key)
    revision, change = t['achievement_revision'], t['update_record']
    raw, review, source = t['source_record_revision'], t['etl_record_result'], t['achievement_source']
    # 只建议当前版本记录的来源。提交时仍在写事务内重新校验。
    latest = db.execute(select(revision.c.snapshot, change.c.source_record_id).select_from(
        revision.join(change, change.c.revision_id == revision.c.id)).where(
        revision.c.achievement_id == key, revision.c.aggregate_version == work.version,
        change.c.field_path == 'source_record_ids')).first()
    candidate = None
    if latest and latest.snapshot.get('source_revision_id'):
        candidate = db.scalar(select(review.c.id).select_from(
            review.join(raw, review.c.source_revision_id == raw.c.id)
            .join(source, source.c.source_record_id == raw.c.source_record_id)).where(
            raw.c.id == latest.snapshot['source_revision_id'], raw.c.source_record_id == latest.source_record_id,
            source.c.achievement_id == key, source.c.match_method.in_(('MANUAL_CANDIDATE_REVIEW', 'CATALOG_MATCH')),
            review.c.status == 'PASSED').order_by(review.c.id.desc()).limit(1))
    return {**links(db, t, work), 'latest_review_id': str(candidate) if candidate else None}


@router.post('/works/{key}', summary='维护成果辅助领域', **contract(dict, True))
def save_links(key: Id, payload: Links, actor=Depends(auth.require_csrf)):
    t = tables()
    f, link, a = t['research_field'], t['achievement_field'], t['achievement']
    with verified_mutation(actor) as db:
        work = work_row(db, t, key, True)
        if payload.version != work.version:
            raise HTTPException(409, '成果已变化，请重新读取')
        ids = sorted(set(payload.field_ids) - {work.primary_field_id})
        if ids and len(db.scalars(select(f.c.id).where(f.c.id.in_(ids), f.c.active.is_(True)).with_for_update()).all()) != len(ids):
            raise HTTPException(404, '存在无效领域')
        before = links(db, t, work)
        if before['field_ids'] == list(map(str, ids)):
            return before
        db.execute(delete(link).where(link.c.achievement_id == key, link.c.field_id != work.primary_field_id))
        if ids:
            db.execute(insert(link), [dict(achievement_id=key, field_id=i) for i in ids])
        version = work.version + 1
        db.execute(update(a).where(a.c.id == key).values(version=version))
        snapshot = achievement_snapshot(db, t, work, None)
        snapshot.pop('source_revision_id', None)
        db.execute(insert(t['achievement_revision']).values(achievement_id=key, aggregate_version=version,
                   snapshot=snapshot, actor_id=actor.id, reason='维护辅助领域', rule_version='catalog-v1'))
        db.execute(insert(t['outbox_event']).values(achievement_id=key, aggregate_version=version, event_type='UPSERT'))
        audit(db, actor.id, key, 'WORK_FIELDS', entity_type='achievement', before=before['field_ids'], after=list(map(str, ids)))
        return links(db, t, work_row(db, t, key))


@public_router.get('/api/fields', summary='查找主领域与辅助领域选项', **c.contract(list[dict], 422))
def options(q: str = Query('', max_length=100), db=Depends(connection)):
    f = tables()['research_field']
    term = q.strip()
    stmt = select(f.c.id, f.c.name, f.c.code).where(f.c.active.is_(True))
    if term:
        stmt = stmt.where(f.c.name.contains(term, autoescape=True) | f.c.code.contains(term, autoescape=True)
                          | cast(f.c.aliases, String).contains(term, autoescape=True))
    return [dict(key=str(r.id), label=r.name, code=r.code)
            for r in db.execute(stmt.order_by(f.c.name, f.c.id).limit(100))]

class UndoSource(Input):
    version: Id
    review_id: Id
    reason: str = Field(min_length=4, max_length=500)


@router.post('/works/{key}/undo-source', summary='撤销最近一次重复来源关联并退回复核', **contract(dict, True))
def undo_source(key: Id, data: UndoSource, actor=Depends(auth.require_csrf)):
    t = tables()
    etl, raw, links_table = (t[k] for k in ('etl_record_result', 'source_record_revision', 'achievement_source'))
    changes, revisions = t['update_record'], t['achievement_revision']
    with verified_mutation(actor) as db:
        review = db.execute(select(etl).where(etl.c.id == data.review_id).with_for_update()).first()
        work = work_row(db, t, key, lock=True)
        if not review or review.status != 'PASSED' or work.version != data.version:
            raise HTTPException(409, '复核记录或成果已变化，请重新核对')
        source_id = db.scalar(select(raw.c.source_record_id).where(raw.c.id == review.source_revision_id))
        change = db.execute(select(changes.c.id, revisions.c.snapshot).select_from(
            changes.join(revisions, changes.c.revision_id == revisions.c.id)).where(
                revisions.c.achievement_id == key, revisions.c.aggregate_version == work.version,
                changes.c.field_path == 'source_record_ids', changes.c.source_record_id == source_id)).first()
        sources = db.execute(select(links_table).where(links_table.c.achievement_id == key)
                             .order_by(links_table.c.source_record_id).with_for_update()).all()
        if (not change or change.snapshot.get('source_revision_id') != str(review.source_revision_id)
                or len(sources) < 2 or not any(r.source_record_id == source_id and r.match_method in
                ('MANUAL_CANDIDATE_REVIEW', 'CATALOG_MATCH') for r in sources)):
            raise HTTPException(409, '只允许撤销最近一次重复来源关联，原始来源必须保留')
        db.execute(delete(links_table).where(links_table.c.achievement_id == key,
                                            links_table.c.source_record_id == source_id))
        version = work.version + 1
        db.execute(update(t['achievement']).where(t['achievement'].c.id == key).values(version=version))
        payload = dict(review.normalized_payload)
        if 'target_version' in payload:
            payload['target_version'] = str(version)
        db.execute(update(etl).where(etl.c.id == review.id).values(
            version=review.version + 1, status='REVIEW_REQUIRED', issues=['CANDIDATE_DUPLICATE'],
            reviewed_by=None, review_reason=None, reviewed_at=None, normalized_payload=payload, achievement_id=key))
        snapshot = achievement_snapshot(db, t, work, review.source_revision_id)
        snapshot['previous_review'] = dict(id=str(review.id), version=str(review.version), issues=review.issues,
            actor=str(review.reviewed_by) if review.reviewed_by else None, reason=review.review_reason,
            time=review.reviewed_at.isoformat() if review.reviewed_at else None)
        revision = db.execute(insert(revisions).values(
            achievement_id=key, aggregate_version=version, snapshot=snapshot, actor_id=actor.id,
            reason='撤销来源关联：' + data.reason, rule_version='undo-source-v1')).inserted_primary_key[0]
        db.execute(insert(changes).values(
            revision_id=revision, field_path='source_record_ids', source_record_id=source_id,
            old_value=[str(r.source_record_id) for r in sources], new_value=snapshot['source_record_ids'],
            manual_override=True, target_type='achievement', target_id=key, actor_id=actor.id, rule_version='undo-source-v1'))
        db.execute(insert(t['outbox_event']).values(achievement_id=key, aggregate_version=version, event_type='UPSERT'))
        audit(db, actor.id, key, 'UNDO_SOURCE', entity_type='achievement', review_id=str(review.id),
              source_record_id=str(source_id), change_id=str(change.id), version=str(version))
        return dict(version=str(version), review_version=str(review.version + 1))


@router.get('/statistics-history', summary='读取已保存的全库历史统计与分类版本', **contract(list[dict]))
def history_stats(before: Id | None = None, db=Depends(connection)):
    s = tables()['statistics_snapshot']
    stmt = select(s).where(s.c.metric_key == METRIC, s.c.definition_version.in_([VERSION, 'primary-field-v3']))
    if before:
        stmt = stmt.where(s.c.id < before)
    results = []
    for row in db.execute(stmt.order_by(s.c.id.desc()).limit(10)):
        basis = row.basis_revisions
        if (row.filters != {} or not isinstance(basis, dict) or not basis.get('public')
                or not _usable_snapshot(row, basis['public'])):
            continue
        results.append(dict(id=str(row.id), definition=row.definition_version,
                            taxonomy_versions=basis.get('taxonomy_versions', []),
                            result=c.Statistics.model_validate(row.result_payload).model_dump()))
    return results
