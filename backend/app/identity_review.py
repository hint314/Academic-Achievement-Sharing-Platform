"""只核实单条署名，不合并门户或复制账号授权。"""
from math import sqrt
from typing import Literal

from fastapi import Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import insert, select, update

from . import auth
from .catalog import Id, catalog_mutation, contract
from .claims import Input, audit
from .db import connection, tables
from .matching import norm
from .portal_resolution import save_correction
from .reviews import now, protected_fields


def score_identity(left, right):
    def same(key):
        return bool(left.get(key) and left[key] == right.get(key))
    def conflict(key):
        return bool(left.get(key) and right.get(key) and not same(key))
    a, b = left['coauthors'], right['coauthors']
    x, y = left['fields'], right['fields']
    features = dict(orcid=int(same('orcid')), institution=int(same('institution')),
                    name=int(bool(left['names'] & right['names'])), domain=int(same('domain')),
                    coauthors=len(a & b)/max(1, len(a | b)), fields=len(x & y)/sqrt(max(1, len(x)*len(y))))
    score = sum(features[k]*weight for k, weight in dict(
        orcid=.35, institution=.20, name=.15, domain=.10, coauthors=.10, fields=.10).items())
    blocked = conflict('orcid') or (conflict('institution') and not features['name'])
    return round(score, 6), features, blocked


def match_person(db, t, person, entry, field, institution):
    # 缺少可靠 ORCID 时即使其余特征全中也只有 0.65，直接独立建档。
    if not person.orcid:
        return None
    s, rel, work = t['scholar'], t['achievement_scholar'], t['achievement']
    match = db.execute(select(s).where(s.c.orcid == person.orcid).with_for_update()).first()
    if not match:
        return None
    ids = select(rel.c.achievement_id).where(rel.c.scholar_id == match.id)
    rows = db.execute(select(work.c.primary_field_id, rel.c.raw_name, rel.c.scholar_id, rel.c.evidence_source)
        .select_from(work.join(rel)).where(work.c.id.in_(ids), work.c.publication_status == 'PUBLISHED',
        work.c.merged_into_id.is_(None)).order_by(work.c.id.desc(), rel.c.id).limit(500)).all()
    domains = {r.evidence_source.get('public_domain') for r in rows
               if r.scholar_id == match.id and isinstance(r.evidence_source, dict)}
    left = dict(orcid=person.orcid, institution=institution, names={norm(person.name)},
                domain=person.public_domain, fields={field},
                coauthors={norm(p.name) for p in entry.contributors if p != person})
    right = dict(orcid=match.orcid, institution=match.institution_id,
                 names={norm(n) for n in [match.name, match.chinese_name, match.english_name, *(match.aliases or [])] if n},
                 domain=person.public_domain if person.public_domain in domains else None,
                 fields={r.primary_field_id for r in rows if r.primary_field_id},
                 coauthors={norm(r.raw_name) for r in rows if r.scholar_id != match.id})
    score, features, blocked = score_identity(left, right)
    if score < .70 or blocked:
        return None
    return dict(candidate_id=match.id, score=score, state='AUTO' if score >= .88 else 'PENDING',
                evidence=dict(features=features, version=str(match.version), name=match.name))


class IdentityDecision(Input):
    action: Literal['CONFIRMED', 'SEPARATE']
    reason: str = Field(min_length=4, max_length=500)


def register_identity(router):
    @router.get('/identities', summary='按状态查看署名候选及历史决定', **contract(list[dict]))
    def queue(state: Literal['PENDING','CONFIRMED','SEPARATE','AUTO'] = 'PENDING',
              page: int = Query(1, ge=1, le=10000), db=Depends(connection)):
        t = tables()
        r, rel, raw, work = (t[k] for k in ('catalog_identity','achievement_scholar','source_record','achievement'))
        rows = db.execute(select(r, rel.c.raw_name, raw.c.source_url, work.c.title)
            .select_from(r.join(rel).join(raw, raw.c.id == r.c.source_record_id).join(work, work.c.id == rel.c.achievement_id))
            .where(r.c.state == state).order_by(r.c.id.desc()).limit(20).offset((page-1)*20))
        return [dict(id=str(x.id), title=x.title, original=x.raw_name, candidate=str(x.candidate_id),
                     evidence=x.evidence, score=float(x.score), reason=x.reason, source=x.source_url) for x in rows]

    @router.post('/identities/{key}', summary='确认同一学者或分别保留', **contract(dict, True))
    def decide(key: Id, payload: IdentityDecision, actor=Depends(auth.require_csrf)):
        t = tables()
        r, rel, work, person = (t[k] for k in ('catalog_identity','achievement_scholar','achievement','scholar'))
        with catalog_mutation(actor) as db:
            row = db.execute(select(r).where(r.c.id == key).with_for_update()).first()
            if not row:
                raise HTTPException(404, '候选不存在')
            if row.state != 'PENDING':
                raise HTTPException(409, '该候选已办理')
            if payload.action == 'CONFIRMED':
                author = db.execute(select(rel).where(rel.c.id == row.contribution_id).with_for_update()).one()
                target = db.execute(select(work).where(work.c.id == author.achievement_id).with_for_update()).one()
                candidate = db.execute(select(person).where(person.c.id == row.candidate_id).with_for_update()).one()
                raw, source = t['source_record'], t['data_source']
                allowed = db.scalar(select(raw.c.id).select_from(raw.join(source)).where(raw.c.id == row.source_record_id,
                                    source.c.enabled.is_(True), source.c.license_status == 'APPROVED').with_for_update())
                p, g = t['scholar_portal'], t['portal_authorization']
                claimed = db.scalar(select(g.c.portal_id).select_from(g.join(p)).where(
                    p.c.scholar_id == row.original_id).with_for_update())
                existing = db.scalar(select(rel.c.id).where(rel.c.achievement_id == target.id,
                                     rel.c.scholar_id == candidate.id).with_for_update())
                if (existing or not allowed or claimed or author.reviewed_by or author.scholar_id != row.original_id
                    or target.publication_status != 'PUBLISHED' or target.merged_into_id
                    or protected_fields(target.manual_protections) & {'authors','contributors','achievement_scholar'}
                    or str(candidate.version) != row.evidence['version']
                    or candidate.orcid != author.evidence_source.get('orcid')):
                    raise HTTPException(409, '署名、授权或来源条件已变化，请重新核实')
                save_correction(db, t, key, target, author, candidate.id, actor.id, identity=True)
            db.execute(update(r).where(r.c.id == key).values(state=payload.action, reason=payload.reason,
                       reviewer_id=actor.id, decided_at=now()))
            audit(db, actor.id, key, 'IDENTITY_'+payload.action, entity_type='catalog_identity')
            return dict(id=str(key), state=payload.action)
