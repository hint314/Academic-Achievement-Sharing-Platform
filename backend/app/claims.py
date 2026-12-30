"""Five-state claims: private versioned evidence, serialized commands, atomic grants."""
import hashlib
import json
import uuid
from contextlib import contextmanager
from datetime import timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError, OperationalError

from . import contracts
from . import auth
from .db import connection, engine, tables

ACTIVE = ('PENDING_VERIFICATION', 'PENDING_REVIEW')
Status = contracts.ClaimStatus
Identifier = Annotated[str, Field(pattern=r'^[1-9][0-9]{0,18}$')]
RequestKey = Annotated[str, Field(min_length=8, max_length=100, pattern=r'^[A-Za-z0-9_-]+$')]
router = APIRouter(prefix='/api', dependencies=[Depends(auth.browser_write_protection)])


@contextmanager
def mutation():
    try:
        with engine().begin() as db:
            yield db
    except (IntegrityError, OperationalError) as error:
        if error.orig.args[0] in (1062, 1205, 1213):
            raise HTTPException(409, '并发操作发生冲突，请刷新后重试') from None
        raise


@contextmanager
def verified_mutation(actor):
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
        if role != actor.role:
            raise HTTPException(403, '账号角色已变化，请刷新后重试')
        yield db


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


def https_url(value):
    if value is not None and (value.scheme != 'https' or value.username or value.password):
        raise ValueError('链接必须使用HTTPS，且不能包含用户名或密码')
    return value


HttpsUrl = Annotated[
    HttpUrl,
    AfterValidator(https_url),
    Field(description='仅限 HTTPS，禁止在链接中包含用户名或密码',
          json_schema_extra={'pattern': r'^[Hh][Tt][Tt][Pp][Ss]://[^/@?#\s]+(?:[/?#]|$)'}),
]


class EvidenceLink(Input):
    label: str = Field(min_length=2, max_length=100)
    url: HttpsUrl


class Material(Input):
    note: str = Field(min_length=10, max_length=5000)
    links: list[EvidenceLink] = Field(min_length=1, max_length=5)


class Submission(Material):
    scholar_id: Identifier
    request_key: RequestKey
    claimed_name: str = Field(min_length=2, max_length=100)
    claimed_institution: str = Field(min_length=2, max_length=255)
    contact: str = Field(min_length=5, max_length=254, pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


class Command(Input):
    command_key: RequestKey
    expected_version: Identifier


class Supplement(Command, Material):
    pass


class Decision(Command):
    action: Literal['verify', 'reject_verification', 'request_materials', 'approve', 'reject']
    reason: str = Field(min_length=2, max_length=1000)
    internal_note: str = Field(default='', max_length=2000)


class PortalEdit(Input):
    expected_version: Identifier
    public: bool = Field(strict=True)
    public_bio: str = Field(max_length=5000)
    research_interests: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(max_length=20)
    homepage_url: HttpsUrl | None = None


def fingerprint(payload, action=''):
    value = payload.model_dump(mode='json')
    return hashlib.sha256((action + json.dumps(value, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()


def stamp(value):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def acknowledgement(row):
    return {'id': str(row.id), 'status': row.status, 'version': str(row.version)}


def audit(db, actor_id, entity_id, action, entity_type='claim', **details):
    # Contact, proof URLs, notes and reasons deliberately stay out of the audit log.
    db.execute(insert(tables()['audit_log']).values(
        actor_id=actor_id, entity_type=entity_type, entity_id=entity_id,
        action=action, trace_id=uuid.uuid4().hex, details=details,
    ))


def store_private(db, actor_id, payload):
    key = 'claim-' + uuid.uuid4().hex
    db.execute(insert(tables()['private_claim_payload']).values(object_key=key, payload=payload, created_by=actor_id))
    return key


def read_private(db, key):
    p = tables()['private_claim_payload']
    return db.execute(select(p.c.payload).where(p.c.object_key == key)).scalar() or {}


def summary(row, db):
    t = tables()
    person = db.execute(select(t['scholar'].c.id, t['scholar'].c.name)
                        .select_from(t['scholar'].join(t['scholar_portal']))
                        .where(t['scholar_portal'].c.id == row.portal_id)).one()
    return claim_summary(row, person.id, person.name)


def claim_summary(row, scholar_id, scholar_name):
    return {**acknowledgement(row), 'portal_id': str(row.portal_id), 'scholar_id': str(scholar_id),
            'scholar_name': scholar_name, 'supplement_requested': bool(row.supplement_requested),
            'created_at': stamp(row.created_at)}


def detail(row, db, admin=False):
    t = tables()
    m = t['claim_material']
    materials = db.execute(select(m).where(m.c.claim_id == row.id).order_by(m.c.material_version)).all()
    result = {**summary(row, db), 'claimed_name': row.claimed_name,
              'claimed_institution': row.claimed_institution,
              'contact': read_private(db, row.contact_object_key).get('contact'),
              'decision_reason': row.decision_reason, 'supplement_reason': row.supplement_reason,
              'reviewed_at': stamp(row.reviewed_at),
              'materials': [{'version': item.material_version, 'created_at': stamp(item.created_at),
                             **read_private(db, item.object_key)} for item in materials]}
    if admin:
        a = t['account']
        result['applicant_login'] = db.execute(select(a.c.login_name).where(a.c.id == row.applicant_id)).scalar_one()
        result['review_history'] = (row.verification_evidence or {}).get('events', [])
    return result


def find_claim(db, claim_id, identity, admin=False, lock=False):
    t = tables()
    c = t['claim_application']
    # Claimants only address their own records, even when guessing an existing ID.
    condition = [c.c.id == claim_id]
    if not admin:
        condition.append(c.c.applicant_id == identity.id)
    initial = db.execute(select(c).where(*condition)).first()
    if not initial:
        raise HTTPException(404, '申请不存在或无权访问')
    if lock:
        # All claim mutations take the same portal -> claim lock order.
        p = t['scholar_portal']
        db.execute(select(p.c.id).where(p.c.id == initial.portal_id).with_for_update()).one()
        initial = db.execute(select(c).where(*condition).with_for_update()).one()
    return initial


def replay_command(db, claim, identity, payload, action):
    t = tables()['claim_command']
    previous = db.execute(select(t).where(t.c.claim_id == claim.id, t.c.actor_id == identity.id,
                                         t.c.command_key == payload.command_key).with_for_update()).first()
    if previous:
        if previous.request_hash != fingerprint(payload, action):
            raise HTTPException(409, '操作标识已用于其他内容，请刷新后重试')
        return {'id': str(claim.id), 'status': previous.result_status, 'version': str(previous.result_version)}
    if claim.version != int(payload.expected_version) or claim.status not in ACTIVE:
        raise HTTPException(409, '申请状态或版本已变化，请刷新后重试')
    return None


def save_command(db, claim, identity, payload, action, **changes):
    c, command = tables()['claim_application'], tables()['claim_command']
    db.execute(update(c).where(c.c.id == claim.id, c.c.version == claim.version)
               .values(version=claim.version + 1, **changes))
    current = db.execute(select(c).where(c.c.id == claim.id)).one()
    db.execute(insert(command).values(claim_id=claim.id, actor_id=identity.id, command_key=payload.command_key,
                                      request_hash=fingerprint(payload, action), result_status=current.status,
                                      result_version=current.version))
    audit(db, identity.id, claim.id, 'CLAIM_' + action.upper(),
          previous_status=claim.status, status=current.status, version=str(current.version))
    return acknowledgement(current)


@router.post('/me/claims', status_code=201, summary='提交认领并进入待验证',
             **contracts.contract(contracts.ClaimReceipt, 404, 409, 422, created=True, replay=True, access='登录', write=True))
def submit_claim(payload: Submission, response: Response, identity=Depends(auth.require_csrf)):
    t = tables()
    c, p, grant = (t[n] for n in ('claim_application', 'scholar_portal', 'portal_authorization'))
    digest = fingerprint(payload)
    with verified_mutation(identity) as db:
        # A retry remains valid even after its successful claim's portal is hidden.
        previous = db.execute(select(c).where(c.c.applicant_id == identity.id, c.c.request_key == payload.request_key)).first()
        if previous:
            if previous.submission_hash != digest:
                raise HTTPException(409, '申请标识已用于其他内容，请重新提交')
            response.status_code = 200
            return acknowledgement(previous)
        portal = db.execute(select(p).where(p.c.scholar_id == int(payload.scholar_id), p.c.public.is_(True))
                            .with_for_update()).first()
        if not portal:
            raise HTTPException(404, '公开学者门户不存在')
        # Current reads also observe an identical submission that just finished waiting for the portal lock.
        previous = db.execute(select(c).where(c.c.applicant_id == identity.id, c.c.request_key == payload.request_key)
                              .with_for_update()).first()
        if previous:
            if previous.submission_hash != digest:
                raise HTTPException(409, '申请标识已用于其他内容，请重新提交')
            response.status_code = 200
            return acknowledgement(previous)
        if db.execute(select(grant.c.portal_id).where(grant.c.portal_id == portal.id).with_for_update()).first():
            raise HTTPException(409, '该门户已经认领，无法重复申请')
        if db.execute(select(c.c.id).where(c.c.portal_id == portal.id, c.c.status.in_(ACTIVE)).with_for_update()).first():
            raise HTTPException(409, '该门户已有待处理申请，请稍后再试')
        contact_key = store_private(db, identity.id, {'contact': payload.contact})
        claim_id = db.execute(insert(c).values(
            portal_id=portal.id, applicant_id=identity.id, request_key=payload.request_key,
            claimed_name=payload.claimed_name, claimed_institution=payload.claimed_institution,
            contact_object_key=contact_key, submission_hash=digest,
        )).inserted_primary_key[0]
        key = store_private(db, identity.id, {'note': payload.note, 'links': [x.model_dump(mode='json') for x in payload.links]})
        db.execute(insert(t['claim_material']).values(claim_id=claim_id, material_version=1,
                                                     object_key=key, submitted_by=identity.id))
        audit(db, identity.id, claim_id, 'CLAIM_SUBMITTED', version='1')
        return {'id': str(claim_id), 'status': 'PENDING_VERIFICATION', 'version': '1'}


def list_claims(db, status, page, page_size, identity=None, q=''):
    t = tables()
    c, p, s, a = (t[key] for key in ('claim_application', 'scholar_portal', 'scholar', 'account'))
    source = c.join(p, p.c.id == c.c.portal_id).join(s, s.c.id == p.c.scholar_id)
    columns = [c, s.c.id.label('person_id'), s.c.name.label('person_name')]
    conditions = []
    if identity is None:
        source = source.join(a, a.c.id == c.c.applicant_id)
        columns.append(a.c.login_name)
        if q.strip():
            conditions.append(or_(*(field.contains(q.strip(), autoescape=True) for field in
                                    (a.c.login_name, s.c.name, c.c.claimed_name, c.c.claimed_institution))))
    if identity is not None:
        conditions.append(c.c.applicant_id == identity.id)
    if status:
        conditions.append(c.c.status == status)
    rows = db.execute(select(*columns).select_from(source).where(*conditions).order_by(c.c.created_at.desc(), c.c.id.desc())
                      .offset((page - 1) * page_size).limit(page_size)).all()
    total = db.execute(select(func.count()).select_from(source).where(*conditions)).scalar_one()
    items = []
    for row in rows:
        item = claim_summary(row, row.person_id, row.person_name)
        if identity is None:
            item.update(applicant_login=row.login_name, claimed_institution=row.claimed_institution)
        items.append(item)
    return {'items': items, 'total': total, 'page': page, 'page_size': page_size}


@router.get('/me/claims', summary='本人申请列表',
            **contracts.contract(contracts.Page[contracts.ClaimSummary], 422, access='申请人'))
def my_claims(status: Status | None = None, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
              identity=Depends(auth.current_identity), db=Depends(connection)):
    return list_claims(db, status, page, page_size, identity)


@router.get('/me/claims/{claim_id}', summary='本人申请详情',
            **contracts.contract(contracts.ClaimDetail, 404, 422, access='申请人'))
def my_claim(claim_id: int, identity=Depends(auth.current_identity), db=Depends(connection)):
    return detail(find_claim(db, claim_id, identity), db)


@router.get('/admin/claims', summary='审核队列',
            **contracts.contract(contracts.Page[contracts.AdminClaimSummary], 403, 422, access='管理员'))
def admin_claims(status: Status | None = None, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                 q: str = Query('', max_length=100), identity=Depends(auth.require_admin), db=Depends(connection)):
    return list_claims(db, status, page, page_size, q=q.strip())


@router.get('/admin/claims/{claim_id}', summary='管理员申请详情',
            **contracts.contract(contracts.AdminClaimDetail, 403, 404, 422, access='管理员'))
def admin_claim(claim_id: int, identity=Depends(auth.require_admin), db=Depends(connection)):
    return detail(find_claim(db, claim_id, identity, admin=True), db, admin=True)


@router.post('/me/claims/{claim_id}/materials', summary='追加材料',
             **contracts.contract(contracts.ClaimReceipt, 404, 409, 422, access='申请人', write=True))
def supplement(claim_id: int, payload: Supplement, identity=Depends(auth.require_csrf)):
    with verified_mutation(identity) as db:
        claim = find_claim(db, claim_id, identity, lock=True)
        previous = replay_command(db, claim, identity, payload, 'supplement')
        if previous:
            return previous
        material = tables()['claim_material']
        version = db.execute(select(material.c.material_version).where(material.c.claim_id == claim.id)
                             .order_by(material.c.material_version.desc()).limit(1).with_for_update()).scalar() or 0
        key = store_private(db, identity.id, {'note': payload.note, 'links': [x.model_dump(mode='json') for x in payload.links]})
        db.execute(insert(material).values(claim_id=claim.id, material_version=version + 1,
                                           object_key=key, submitted_by=identity.id))
        return save_command(db, claim, identity, payload, 'supplement', supplement_requested=False)


@router.post('/me/claims/{claim_id}/withdraw', summary='撤回申请',
             **contracts.contract(contracts.ClaimReceipt, 404, 409, 422, access='申请人', write=True))
def withdraw(claim_id: int, payload: Command, identity=Depends(auth.require_csrf)):
    with verified_mutation(identity) as db:
        claim = find_claim(db, claim_id, identity, lock=True)
        previous = replay_command(db, claim, identity, payload, 'withdraw')
        return previous or save_command(db, claim, identity, payload, 'withdraw', status='WITHDRAWN', supplement_requested=False)


@router.post('/admin/claims/{claim_id}/actions', summary='验证、要求补件或审核',
             **contracts.contract(contracts.ClaimReceipt, 404, 409, 422, access='管理员且非申请人', write=True))
def decide(claim_id: int, payload: Decision, identity=Depends(auth.require_csrf), admin=Depends(auth.require_admin)):
    t = tables()
    with verified_mutation(identity) as db:
        claim = find_claim(db, claim_id, identity, admin=True, lock=True)
        if claim.applicant_id == identity.id:
            raise HTTPException(403, '不能审核自己的认领申请')
        previous = replay_command(db, claim, identity, payload, payload.action)
        if previous:
            return previous
        expected_status = {'verify': 'PENDING_VERIFICATION', 'reject_verification': 'PENDING_VERIFICATION',
                           'approve': 'PENDING_REVIEW', 'reject': 'PENDING_REVIEW'}
        if payload.action != 'request_materials' and claim.status != expected_status[payload.action]:
            raise HTTPException(409, '当前状态不能执行此操作，请刷新后重试')
        if claim.supplement_requested and payload.action in ('verify', 'approve'):
            raise HTTPException(409, '申请人尚未补充所需材料，不能通过验证或审核')
        changes = {}
        if payload.action == 'request_materials':
            changes.update(supplement_requested=True, supplement_reason=payload.reason)
        elif payload.action == 'verify':
            changes['status'] = 'PENDING_REVIEW'
        else:
            changes.update(status='APPROVED' if payload.action == 'approve' else 'REJECTED',
                           reviewed_by=identity.id, reviewed_at=auth.now(), decision_reason=payload.reason,
                           supplement_requested=False)
        history = list((claim.verification_evidence or {}).get('events', []))
        history.append({'action': payload.action, 'reason': payload.reason, 'internal_note': payload.internal_note,
                        'actor_id': str(identity.id), 'created_at': stamp(auth.now()), 'version': str(claim.version + 1)})
        changes['verification_evidence'] = {'events': history}
        if payload.action == 'approve':
            a, grant = t['account'], t['portal_authorization']
            applicant = db.execute(select(a).where(a.c.id == claim.applicant_id).with_for_update()).one()
            if not applicant.active:
                raise HTTPException(409, '申请人账号已停用，不能授予门户权限')
            if db.execute(select(grant.c.portal_id).where(grant.c.portal_id == claim.portal_id).with_for_update()).first():
                raise HTTPException(409, '门户已有授权，不能重复认领')
            db.execute(insert(grant).values(portal_id=claim.portal_id, account_id=claim.applicant_id, claim_id=claim.id))
            if applicant.role == 'USER':
                db.execute(update(a).where(a.c.id == applicant.id).values(role='SCHOLAR'))
        return save_command(db, claim, identity, payload, payload.action, **changes)


@router.patch('/me/portals/{portal_id}', summary='更新授权门户',
              **contracts.contract(contracts.EditablePortal, 404, 409, 422, access='门户授权或管理员', write=True))
def edit_portal(portal_id: int, payload: PortalEdit, identity=Depends(auth.require_csrf)):
    t = tables()
    with verified_mutation(identity) as db:
        portal = auth.require_portal_access(portal_id, identity, db, lock=True)
        if portal.version != int(payload.expected_version):
            raise HTTPException(409, '门户已被其他操作更新，请刷新后重试')
        p, s = t['scholar_portal'], t['scholar']
        scholar = db.execute(select(s).where(s.c.id == portal.scholar_id).with_for_update()).one()
        edits = []
        portal_values = {'public_bio': payload.public_bio, 'public': payload.public}
        scholar_values = {'research_interests': list(dict.fromkeys(payload.research_interests)),
                          'homepage_url': str(payload.homepage_url) if payload.homepage_url else None}
        for target, old, values in [('scholar_portal', portal, portal_values), ('scholar', scholar, scholar_values)]:
            for field, value in values.items():
                if getattr(old, field) != value:
                    edits.append((target, old.id, field, getattr(old, field), value))
        if edits:
            db.execute(update(p).where(p.c.id == portal.id).values(**portal_values, version=portal.version + 1))
            if any(item[0] == 'scholar' for item in edits):
                db.execute(update(s).where(s.c.id == scholar.id).values(**scholar_values, version=scholar.version + 1))
            for target, target_id, field, old, new in edits:
                db.execute(insert(t['update_record']).values(
                    target_type=target, target_id=target_id, actor_id=identity.id, field_path=field,
                    old_value=old, new_value=new, manual_override=True, rule_version='portal-edit-v1',
                ))
            audit(db, identity.id, portal.id, 'PORTAL_UPDATED', entity_type='scholar_portal',
                  version=str(portal.version + 1), fields=[item[2] for item in edits])
        return auth.portal_view(portal.id, identity, db)
