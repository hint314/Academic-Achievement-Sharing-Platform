"""仅在仍有公开来源的成果上计算学者合作关系。"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import distinct, func, select

from . import contracts as c
from .institution_graph import InstitutionGraph, institution_graph
from .db import connection, tables
from .search import institution_hits
from .scholar_directory import ScholarHit, contributions, matching_people, summaries
from .statistics import discovery_current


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


def public_authors(t, public_condition, *, reader=None):
    person, portal, rel, work = (t[k] for k in ('scholar', 'scholar_portal', 'achievement_scholar', 'achievement'))
    return (select(person.c.id, person.c.name, func.count(distinct(work.c.id)).label('n'))
            .select_from(person.join(portal).join(rel, rel.c.scholar_id == person.c.id)
                         .join(work, work.c.id == rel.c.achievement_id))
            .where(portal.c.public.is_(True), public_condition(t, reader=reader))
            .group_by(person.c.id, person.c.name))


def counts(rows):
    return [dict(id=str(row.id), name=row.name, count=row.n) for row in rows]


def institution_query(t, public_condition, *, reader=None):
    work, rel, link, org = (t[k] for k in (
        'achievement', 'achievement_scholar', 'contribution_institution', 'institution'))
    # 登记与采集分别使用直接机构和多机构表，同一机构的同一成果仅计一次。
    pairs = select(rel.c.achievement_id, rel.c.institution_id).where(
        rel.c.institution_id.is_not(None)).union_all(
            select(rel.c.achievement_id, link.c.institution_id)
            .select_from(rel.join(link, link.c.contribution_id == rel.c.id))).subquery()
    # 仅物化通过可见性检查的整数对。先去重再计数，排名结束后再读取名称。
    visible = (select(pairs.c.achievement_id, pairs.c.institution_id)
               .select_from(pairs.join(work, work.c.id == pairs.c.achievement_id)
                            .join(org, org.c.id == pairs.c.institution_id))
               .where(public_condition(t, reader=reader), work.c.synthetic.is_(False), org.c.active.is_(True))
               .distinct().cte())
    total = select(func.count(distinct(visible.c.achievement_id))).scalar_subquery()
    count = func.count()
    top = (select(visible.c.institution_id, count.label('n'),
                  func.rank().over(order_by=count.desc()).label('position'))
           .group_by(visible.c.institution_id)
           .order_by(count.desc(), visible.c.institution_id).limit(20).subquery())
    return (select(org.c.id, org.c.name, top.c.n, top.c.position, total.label('total'))
            .select_from(top.join(org, org.c.id == top.c.institution_id))
            .order_by(top.c.n.desc(), org.c.id))


def discovery_router(public_condition):
    router = APIRouter()

    @router.get('/api/relations/institutions/{institution_id}', summary='机构共同署名的公开论文',
                **c.contract(InstitutionGraph, 404, 422))
    def institution_relations(institution_id: int, db=Depends(connection)):
        if not 0 < institution_id < 2**64:
            raise HTTPException(404, '未找到公开机构')
        db.execution_options(isolation_level='REPEATABLE READ')
        return institution_graph(db, tables(), public_condition, institution_id)

    @router.get('/api/statistics/institutions', summary='公开非模拟成果的署名机构排名', **c.contract(Ranking))
    def institutions(db=Depends(connection)):
        t = tables()
        db.execution_options(isolation_level='REPEATABLE READ')
        if discovery_current(db, t):
            rank = t['discovery_rank']
            rows = db.execute(select(rank).order_by(rank.c.n.desc(), rank.c.id)).all()
        else:
            rows = db.execute(institution_query(t, public_condition, reader=db)).all()
        return dict(items=[dict(id=str(r.id), name=r.name, count=r.n, rank=r.position) for r in rows],
                    sample_size=rows[0].total if rows else 0, generated_at=datetime.now(timezone.utc))

    @router.get('/api/scholars', summary='按姓名、本人署名机构和研究领域检索学者',
                **c.contract(c.Page[ScholarHit], 422))
    def scholars(q: str = Query('', max_length=100), page: int = Query(1, ge=1, le=10000),
                 institution: str = Query('', max_length=255), field: str = Query('', max_length=255),
                 db=Depends(connection)):
        q, institution, field = q.strip(), institution.strip(), field.strip()
        if not (q or institution or field):
            raise HTTPException(422, '请输入学者姓名、署名机构或研究领域')
        t = tables()
        db.execution_options(isolation_level='REPEATABLE READ')
        signed = contributions(t, public_condition, db)
        if discovery_current(db, t):
            people = t['discovery_scholar']
            query = select(people)
        else:
            people = t['scholar']
            query = public_authors(t, public_condition, reader=db)
        if q:
            query = query.where(people.c.name.contains(q, autoescape=True))
        query = matching_people(db, query, people, t, signed, institution, field)
        result = query.subquery()
        ordered = select(result).order_by(result.c.n.desc(), result.c.id).offset((page - 1) * 10).limit(10)
        if institution or field:
            # 条件查询只执行一次多表关联。越界页仍需返回真实总数。
            rows = db.execute(ordered.add_columns(func.count().over().label('total'))).all()
            total = rows[0].total if rows else 0
            if not rows and page > 1:
                total = db.scalar(select(func.count()).select_from(result))
        else:
            total = db.scalar(select(func.count()).select_from(result))
            rows = db.execute(ordered).all() if total else []
        return dict(items=summaries(db, t, signed, rows, institution, field),
                    total=total, page=page, page_size=10)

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
