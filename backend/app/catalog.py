"""管理员维护分类和成果的辅助领域。"""
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import String, cast, delete, insert, select, update

from . import auth, contracts as c
from .claims import Input, audit, mutation
from .db import connection, tables
from .reviews import achievement_snapshot

public_router = APIRouter()
router = APIRouter(prefix='/api/admin/catalog', dependencies=[
    Depends(auth.browser_write_protection), Depends(auth.require_admin)])
Id = Annotated[int, Field(ge=1, le=2**64-1)]


@contextmanager
def catalog_mutation(actor):
    # 路由鉴权和写入使用不同事务，重新锁定当前账号与会话，避免撤权后继续提交。
    t = tables()
    account, session = t['account'], t['auth_session']
    with mutation() as db:
        role = db.scalar(select(account.c.role).select_from(account.join(session)).where(
            account.c.id == actor.id, account.c.active.is_(True),
            session.c.token_hash == actor.token_hash, session.c.expires_at > auth.now(),
        ).with_for_update(read=True))
        if role is None:
            raise HTTPException(401, '登录已失效，请重新登录')
        if role != 'ADMIN':
            raise HTTPException(403, '此操作需要管理员权限')
        yield db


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
    with catalog_mutation(actor) as db:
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


@router.get('/works/{key}', summary='读取主领域与辅助领域', **contract(dict))
def get_links(key: Id, db=Depends(connection)):
    t = tables()
    return links(db, t, work_row(db, t, key))


@router.post('/works/{key}', summary='维护成果辅助领域', **contract(dict, True))
def save_links(key: Id, payload: Links, actor=Depends(auth.require_csrf)):
    t = tables()
    f, link, a = t['research_field'], t['achievement_field'], t['achievement']
    with catalog_mutation(actor) as db:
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
