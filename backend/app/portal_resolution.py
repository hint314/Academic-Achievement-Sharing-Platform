"""受理后的成果核验。原始来源、署名顺序和机构证据保持不变。"""
from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import insert, select, update

from .claims import Input
from .reviews import achievement_snapshot, protected_fields


class Resolution(Input):
    confirm: bool = Field(strict=True)
    reason: str = Field(min_length=2, max_length=500)
    achievement_id: int | None = Field(None, ge=1, le=2**64-1)
    expected_version: int | None = Field(None, ge=1, le=2**64-1)
    previous_scholar_id: int | None = Field(None, ge=1, le=2**64-1)


def authorized_portal(db, t, row):
    p, grant, account = t['scholar_portal'], t['portal_authorization'], t['account']
    portal = db.execute(select(p).where(p.c.id == row.portal_id).with_for_update()).one()
    if not db.scalar(select(grant.c.account_id).select_from(grant.join(account)).where(
            account.c.active.is_(True), account.c.role == 'SCHOLAR', grant.c.portal_id == row.portal_id,
            grant.c.account_id == row.applicant_id).with_for_update()):
        raise HTTPException(409, '申请人的授权已失效')
    return portal


def resolve_work(db, t, row, payload, actor, public_condition):
    portal = authorized_portal(db, t, row)
    a, rel = t['achievement'], t['achievement_scholar']
    target = payload.achievement_id
    if not target or not payload.expected_version:
        raise HTTPException(422, '请先核对成果编号与版本')
    if row.kind == 'CORRECT' and target != row.achievement_id:
        raise HTTPException(409, '只能处理原申请指定的成果')
    work = db.execute(select(a).where(a.c.id == target, public_condition(t)).with_for_update()).first()
    if not work:
        raise HTTPException(404, '成果不存在或不可公开')
    if work.version != payload.expected_version or (row.kind == 'CORRECT' and row.target_version != work.version):
        raise HTTPException(409, '成果版本发生变化，请重新核实申请')
    authors = db.execute(select(rel).where(rel.c.achievement_id == target).with_for_update()).all()
    linked = any(x.scholar_id == portal.scholar_id for x in authors)
    if row.kind == 'NEW':
        if not linked or payload.previous_scholar_id:
            raise HTTPException(409, '请先完成来源入库并确认申请人已关联该成果')
        return
    previous = payload.previous_scholar_id
    candidates = [x for x in authors if x.scholar_id == previous]
    if linked or len(candidates) != 1:
        raise HTTPException(409, '目标已关联或原署名不唯一，请核实')
    author = candidates[0]
    if author.reviewed_by or protected_fields(work.manual_protections) & {'authors', 'contributors', 'achievement_scholar'}:
        raise HTTPException(409, '已有人工保护，不能覆盖')
    p, grant, scholar = t['scholar_portal'], t['portal_authorization'], t['scholar']
    old_portal = db.scalar(select(p.c.id).where(p.c.scholar_id == previous).with_for_update())
    if old_portal and db.scalar(select(grant.c.account_id).where(grant.c.portal_id == old_portal).with_for_update()):
        raise HTTPException(409, '原署名已认领，需另行核查')
    people = {s.id: s for s in db.execute(select(scholar).where(
        scholar.c.id.in_([previous, portal.scholar_id])).with_for_update())}
    old, new = people[previous], people[portal.scholar_id]
    if old.orcid or new.name.strip().casefold() != author.raw_name.strip().casefold():
        raise HTTPException(409, '原学者已有 ORCID 或原始姓名与申请人不符，需另行核查')
    if new.institution_id and any(org and org != new.institution_id for org in
                                  (author.institution_id, old.institution_id)):
        raise HTTPException(409, '署名机构不一致，需另行核查')
    save_correction(db, t, row.id, work, author, new.id, actor)


def save_correction(db, t, request_id, work, author, scholar_id, actor, *, identity=False):
    a, rel = t['achievement'], t['achievement_scholar']
    target = work.id
    db.execute(update(rel).where(rel.c.id == author.id).values(scholar_id=scholar_id, reviewed_by=actor))
    version = work.version + 1
    db.execute(update(a).where(a.c.id == target).values(version=version))
    snapshot = achievement_snapshot(db, t, work, None)
    snapshot.pop('source_revision_id', None)
    snapshot['identity_review_id' if identity else 'portal_request_id'] = str(request_id)
    rule = 'identity-review-v1' if identity else 'portal-correction-v1'
    revision = db.execute(insert(t['achievement_revision']).values(
        achievement_id=target, aggregate_version=version, actor_id=actor, snapshot=snapshot,
        reason='管理员确认同一学者' if identity else '管理员核实门户归属纠错', rule_version=rule)).inserted_primary_key[0]
    db.execute(insert(t['update_record']).values(
        revision_id=revision, field_path=f'achievement_scholar.{author.id}.scholar_id',
        old_value=str(author.scholar_id), new_value=str(scholar_id), manual_override=True,
        target_type='achievement', target_id=target, actor_id=actor, rule_version=rule))
    db.execute(insert(t['outbox_event']).values(
        achievement_id=target, aggregate_version=version, event_type='UPSERT'))
