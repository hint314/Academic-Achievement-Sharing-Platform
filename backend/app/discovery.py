"""仅在仍有公开来源的成果上计算学者合作关系。"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import distinct, func, select

from . import contracts as c
from .db import connection, tables
from .search import institution_hits


class ScholarCount(BaseModel):
    id: str
    name: str
    count: int


class InstitutionRank(BaseModel):
    id: str
    name: str
    count: int
    rank: int


class Ranking(BaseModel):
    items: list[InstitutionRank]
    sample_size: int
    generated_at: datetime


class Network(BaseModel):
    scholar: str
    sample_size: int
    synthetic_count: int
    collaborators: int
    edges: list[ScholarCount]
    generated_at: datetime


def public_authors(t, public_condition):
    person, portal, rel, work = (t[k] for k in ('scholar', 'scholar_portal', 'achievement_scholar', 'achievement'))
    return (select(person.c.id, person.c.name, func.count(distinct(work.c.id)).label('n'))
            .select_from(person.join(portal).join(rel, rel.c.scholar_id == person.c.id)
                         .join(work, work.c.id == rel.c.achievement_id))
            .where(portal.c.public.is_(True), public_condition(t))
            .group_by(person.c.id, person.c.name))


def counts(rows):
    return [dict(id=str(row.id), name=row.name, count=row.n) for row in rows]


def discovery_router(public_condition):
    router = APIRouter()

    @router.get('/api/statistics/institutions', summary='公开非模拟成果的署名机构排名', **c.contract(Ranking))
    def institutions(db=Depends(connection)):
        t = tables()
        work, rel, link, org = (t[k] for k in (
            'achievement', 'achievement_scholar', 'contribution_institution', 'institution'))
        # 登记与采集分别使用直接机构和多机构表，同一机构的同一成果仅计一次。
        pairs = select(rel.c.achievement_id, rel.c.institution_id).where(
            rel.c.institution_id.is_not(None)).union(
                select(rel.c.achievement_id, link.c.institution_id)
                .select_from(rel.join(link, link.c.contribution_id == rel.c.id))).subquery()
        visible = (select(pairs.c.achievement_id, org.c.id, org.c.name)
                   .select_from(pairs.join(work, work.c.id == pairs.c.achievement_id)
                                .join(org, org.c.id == pairs.c.institution_id))
                   .where(public_condition(t), work.c.synthetic.is_(False), org.c.active.is_(True))).cte()
        total = select(func.count(distinct(visible.c.achievement_id))).scalar_subquery()
        count = func.count()
        rows = db.execute(select(visible.c.id, visible.c.name, count.label('n'),
            func.rank().over(order_by=count.desc()).label('position'), total.label('total'))
            .group_by(visible.c.id, visible.c.name).order_by(count.desc(), visible.c.id).limit(20)).all()
        return dict(items=[dict(id=str(r.id), name=r.name, count=r.n, rank=r.position) for r in rows],
                    sample_size=rows[0].total if rows else 0, generated_at=datetime.now(timezone.utc))

    @router.get('/api/scholars', summary='检索有公开成果的学者', **c.contract(c.Page[ScholarCount], 422))
    def scholars(q: str = Query(min_length=1, max_length=100), page: int = Query(1, ge=1, le=10000),
                 db=Depends(connection)):
        if not q.strip():
            raise HTTPException(422, '请输入学者姓名')
        t = tables()
        result = public_authors(t, public_condition).where(
            t['scholar'].c.name.contains(q.strip(), autoescape=True)).subquery()
        rows = db.execute(select(result, func.count().over().label('total')).order_by(result.c.n.desc(), result.c.id)
                          .offset((page - 1) * 10).limit(10)).all()
        items = counts(rows)
        total = rows[0].total if rows else 0
        if not rows and page > 1:
            total = db.scalar(select(func.count()).select_from(result))
        return dict(items=items, total=total, page=page, page_size=10)

    @router.get('/api/scholars/{scholar_id}/network', summary='学者合作统计与双次以上合作边',
                **c.contract(Network, 404, 422))
    def network(scholar_id: int, field_id: int | None = Query(None, ge=1, le=2**64-1),
                institution: str = Query('', max_length=255), db=Depends(connection)):
        t = tables()
        person, portal, rel, work = (t[k] for k in ('scholar', 'scholar_portal', 'achievement_scholar', 'achievement'))
        name = db.scalar(select(person.c.name).select_from(person.join(portal))
                         .where(person.c.id == scholar_id, portal.c.public.is_(True)))
        if not name:
            raise HTTPException(404, '未找到公开门户')
        # 先限定中心学者的作品，避免在全库生成两两组合。
        ids = select(work.c.id).where(public_condition(t), work.c.id.in_(
            select(rel.c.achievement_id).where(rel.c.scholar_id == scholar_id)))
        if field_id:
            ids = ids.where(work.c.primary_field_id == field_id)
        if institution.strip():
            ids = ids.where(work.c.id.in_(institution_hits(t, institution)))
        sample = ids.add_columns(work.c.synthetic).subquery()
        sample_size, synthetic_count = db.execute(
            select(func.count(), func.sum(sample.c.synthetic)).select_from(sample)).one()
        pairs = (select(person.c.id, person.c.name, func.count(distinct(rel.c.achievement_id)).label('n'))
                 .select_from(person.join(portal).join(rel, rel.c.scholar_id == person.c.id))
                 .where(rel.c.achievement_id.in_(ids), person.c.id != scholar_id, portal.c.public.is_(True))
                 .group_by(person.c.id, person.c.name).subquery())
        rows = db.execute(select(pairs, func.count().over().label('total'))
                          .order_by(pairs.c.n.desc(), pairs.c.id).limit(20)).all()
        return dict(scholar=name, sample_size=sample_size, synthetic_count=int(synthetic_count or 0),
                    collaborators=rows[0].total if rows else 0,
                    edges=counts(row for row in rows if row.n >= 2), generated_at=datetime.now(timezone.utc))

    return router
