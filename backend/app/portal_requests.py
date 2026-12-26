"""受控的门户展示变更与成果线索，不改动原始署名和存证。"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import exists, func, insert, select, update

from . import auth, contracts as c
from .claims import Input, audit, verified_mutation
from .db import connection, tables
from .portal_resolution import Resolution, authorized_portal, resolve_work


class Proposal(Input):
    kind: Literal['ADD', 'REMOVE', 'NEW', 'CORRECT']
    achievement_id: int | None = Field(None, ge=1, le=2**64-1)
    evidence: str = Field(min_length=4, max_length=1000)
    request_key: str = Field(pattern=r'^[A-Za-z0-9_-]{8,64}$')


class PortalDecision(Input):
    approve: bool
    reason: str = Field(min_length=2, max_length=500)


class Ticket(BaseModel):
    id: str
    portal_id: str
    scholar: str
    achievement_id: str | None
    kind: str
    evidence: str
    status: str
    reason: str | None
    resolution: str | None = None
    resolved_achievement_id: str | None = None


def visible_ids(t, portal_id, scholar_id):
    r, rel = t['portal_request'], t['achievement_scholar']
    latest = (select(func.max(r.c.id)).where(r.c.portal_id == portal_id, r.c.status == 'APPROVED')
              .group_by(r.c.achievement_id))
    overrides = select(r.c.achievement_id, r.c.kind).where(r.c.id.in_(latest)).subquery()
    original = select(rel.c.achievement_id).where(
        rel.c.scholar_id == scholar_id, rel.c.achievement_id.not_in(select(overrides.c.achievement_id)))
    return original.union(select(overrides.c.achievement_id).where(overrides.c.kind == 'ADD'))


def ticket_query(t):
    s, p = t['scholar'], t['scholar_portal']
    r = t['portal_request']
    done = t['portal_resolution']
    return select(r, s.c.name.label('scholar'), done.c.reason.label('resolution'),
                  done.c.achievement_id.label('result_id')).select_from(
        r.join(p).join(s, s.c.id == p.c.scholar_id).outerjoin(done, done.c.request_id == r.c.id))


def unfinished(t):
    r, done = t['portal_request'], t['portal_resolution']
    return ~exists().where(done.c.request_id == r.c.id).correlate(r)


def view(row):
    status = row.status
    if row.resolution:
        status = 'RESOLVED' if row.result_id else 'CLOSED'
    return dict(resolution=row.resolution, resolved_achievement_id=str(row.result_id) if row.result_id else None,
                id=str(row.id), portal_id=str(row.portal_id), scholar=row.scholar, kind=row.kind,
                achievement_id=str(row.achievement_id) if row.achievement_id else None,
                status=status, reason=row.reason, evidence=row.evidence)


def request_router(public_condition):
    router = APIRouter(prefix='/api', dependencies=[Depends(auth.browser_write_protection)])

    def validate(db, t, portal, kind, target):
        if kind == 'NEW':
            if target is not None:
                raise HTTPException(422, '未入库成果无需填写已有成果编号')
            return None
        if not target:
            raise HTTPException(422, '请填写已有成果编号')
        a = t['achievement']
        version = db.scalar(select(a.c.version).where(a.c.id == target, public_condition(t)).with_for_update())
        if version is None:
            raise HTTPException(404, '成果不存在或不可公开')
        if kind in ('ADD', 'REMOVE'):
            linked = db.scalar(select(a.c.id).where(a.c.id == target, a.c.id.in_(
                visible_ids(t, portal.id, portal.scholar_id))))
            if bool(linked) == (kind == 'ADD'):
                raise HTTPException(409, '成果关联状态已变化，请刷新门户')
        return version

    @router.post('/me/portals/{portal_id}/requests', summary='提交门户展示变更或成果线索',
                 **c.contract(Ticket, 404, 409, 422, access='已认领学者', write=True))
    def propose(portal_id: int, payload: Proposal, identity=Depends(auth.require_csrf)):
        t = tables()
        r = t['portal_request']
        if identity.role != 'SCHOLAR':
            raise HTTPException(403, '仅限已认领学者')
        with verified_mutation(identity) as db:
            portal = auth.require_portal_access(portal_id, identity, db, lock=True)
            previous = db.execute(ticket_query(t).where(r.c.applicant_id == identity.id,
                                  r.c.request_key == payload.request_key)).first()
            if previous:
                if previous.portal_id != portal_id or any(getattr(previous, k) != v for k, v in payload.model_dump().items()):
                    raise HTTPException(409, '请求编号已用于其他申请')
                return view(previous)
            version = validate(db, t, portal, payload.kind, payload.achievement_id)
            if db.scalar(select(exists().where(r.c.portal_id == portal_id, unfinished(t),
                         r.c.status.in_(['PENDING', 'ACCEPTED']),
                         r.c.kind == payload.kind, r.c.achievement_id == payload.achievement_id,
                         # 新成果尚无目标编号，须按线索区分不同补录申请。
                         r.c.evidence == payload.evidence if payload.kind == 'NEW' else True))):
                raise HTTPException(409, '相同申请正在审核')
            key = db.execute(insert(r).values(portal_id=portal_id, applicant_id=identity.id,
                             target_version=version, **payload.model_dump())).inserted_primary_key[0]
            audit(db, identity.id, key, 'PORTAL_REQUEST_CREATED', entity_type='portal_request')
            return view(db.execute(ticket_query(t).where(r.c.id == key)).one())

    @router.get('/me/portal-requests', summary='本人申请记录或管理员待审队列',
                **c.contract(c.Page[Ticket], 403, 422, access='申请人或管理员'))
    def queue(page: int = Query(1, ge=1, le=10000), portal_id: int | None = None,
              stage: Literal['PENDING', 'ACCEPTED', 'FINISHED'] = 'PENDING',
              identity=Depends(auth.current_identity), db=Depends(connection)):
        t = tables()
        r = t['portal_request']
        if identity.role == 'ADMIN':
            condition = ~unfinished(t) if stage == 'FINISHED' else (r.c.status == stage) & unfinished(t)
        else:
            condition = r.c.applicant_id == identity.id
        if portal_id is not None:
            condition &= r.c.portal_id == portal_id
        rows = db.execute(ticket_query(t).where(condition).order_by(r.c.id.desc()).limit(20).offset((page-1)*20)).all()
        total = db.scalar(select(func.count()).select_from(r).where(condition))
        return dict(items=[view(row) for row in rows], total=total, page=page, page_size=20)

    @router.post('/admin/portal-requests/{key}', summary='复核门户关联或接收线索',
                 **c.contract(Ticket, 404, 409, 422, access='管理员', write=True))
    def review(key: int, payload: PortalDecision, identity=Depends(auth.require_csrf), admin=Depends(auth.require_admin)):
        t = tables()
        r = t['portal_request']
        with verified_mutation(identity) as db:
            row = db.execute(select(r).where(r.c.id == key).with_for_update()).first()
            if not row:
                raise HTTPException(404, '未找到申请')
            if row.applicant_id == admin.id:
                raise HTTPException(403, '不能审核自己的申请')
            if row.status != 'PENDING':
                raise HTTPException(409, '该申请已处理，请刷新队列')
            status = 'REJECTED'
            if payload.approve:
                portal = authorized_portal(db, t, row)
                # 展示按申请编号取最新批准项，不能把已被替代的旧单标成已生效。
                if row.kind in ('ADD', 'REMOVE') and db.scalar(select(exists().where(
                        r.c.portal_id == row.portal_id, r.c.achievement_id == row.achievement_id,
                        r.c.status == 'APPROVED', r.c.id > row.id))):
                    raise HTTPException(409, '已有更新的展示决定，请驳回这条旧申请')
                if validate(db, t, portal, row.kind, row.achievement_id) != row.target_version:
                    raise HTTPException(409, '成果版本已更新，请驳回并重新提交')
                status = 'APPROVED' if row.kind in ('ADD', 'REMOVE') else 'ACCEPTED'
            db.execute(update(r).where(r.c.id == key).values(status=status, reason=payload.reason,
                        reviewer_id=admin.id, decided_at=func.utc_timestamp()))
            audit(db, admin.id, key, 'PORTAL_REQUEST_' + status, entity_type='portal_request')
            return view(db.execute(ticket_query(t).where(r.c.id == key)).one())

    @router.post('/admin/portal-requests/{key}/resolve', summary='核实已受理的补录和归属纠错线索',
                 **c.contract(Ticket, 404, 409, 422, access='管理员', write=True))
    def resolve(key: int, payload: Resolution, identity=Depends(auth.require_csrf), admin=Depends(auth.require_admin)):
        t = tables()
        r, done = t['portal_request'], t['portal_resolution']
        with verified_mutation(identity) as db:
            row = db.execute(select(r).where(r.c.id == key).with_for_update()).first()
            if not row:
                raise HTTPException(404, '未找到申请')
            if row.applicant_id == admin.id:
                raise HTTPException(403, '不能办理自己的申请')
            if row.status != 'ACCEPTED' or row.kind not in ('NEW', 'CORRECT') or db.scalar(
                    select(done.c.request_id).where(done.c.request_id == key).with_for_update()):
                raise HTTPException(409, '该申请不在待核实队列')
            if payload.confirm:
                resolve_work(db, t, row, payload, admin.id, public_condition)
            db.execute(insert(done).values(request_id=key, reviewer_id=admin.id, reason=payload.reason,
                        achievement_id=payload.achievement_id if payload.confirm else None))
            action = 'PORTAL_REQUEST_RESOLVED' if payload.confirm else 'PORTAL_REQUEST_CLOSED'
            audit(db, admin.id, key, action, entity_type='portal_request')
            return view(db.execute(ticket_query(t).where(r.c.id == key)).one())

    return router
