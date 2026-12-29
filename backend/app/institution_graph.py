"""从公开论文署名中计算机构合作，限制起点论文数与返回机构数。"""
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import select


class Paper(BaseModel):
    id: str
    title: str
    year: int | None


class InstitutionGroup(BaseModel):
    id: str
    name: str
    works: list[Paper]


class InstitutionGraph(BaseModel):
    groups: list[InstitutionGroup]
    scope: str


def institution_graph(db, t, public_condition, key):
    work, rel, link, org = (t[k] for k in (
        'achievement', 'achievement_scholar', 'contribution_institution', 'institution'))
    joined = rel.join(link, link.c.contribution_id == rel.c.id)
    ids = select(rel.c.achievement_id).where(rel.c.institution_id == key).union(
        select(rel.c.achievement_id).select_from(joined).where(link.c.institution_id == key))
    papers = db.execute(
        select(work.c.id, work.c.title, work.c.year)
        .where(work.c.id.in_(ids), work.c.achievement_type == 'paper',
               work.c.synthetic.is_(False), public_condition(t, reader=db))
        .order_by(work.c.year.desc(), work.c.id).limit(100)
    ).all()
    if not papers:
        raise HTTPException(404, '未找到公开论文')
    included = rel.c.achievement_id.in_([p.id for p in papers])
    pairs = select(rel.c.achievement_id, rel.c.institution_id).where(included).union(
        select(rel.c.achievement_id, link.c.institution_id).select_from(joined)
        .where(included)).subquery()
    rows = db.execute(select(org.c.id, org.c.name, pairs.c.achievement_id)
                      .select_from(org.join(pairs, org.c.id == pairs.c.institution_id))
                      .where(org.c.active.is_(True)))
    names, signed = {}, {}
    for row in rows:
        names[row.id] = row.name
        signed.setdefault(row.id, set()).add(row.achievement_id)
    if key not in names:
        raise HTTPException(404, '未找到公开机构')
    neighbors = sorted(signed.keys() - {key}, key=lambda k: (-len(signed[k]), k))[:18]
    signed[key] = set().union(*(signed[k] for k in neighbors))
    groups = [dict(id=str(k), name=names[k],
                   works=[dict(id=str(p.id), title=p.title, year=p.year)
                          for p in papers if p.id in signed[k]]) for k in [key, *neighbors]]
    return dict(groups=groups, scope=f'按机构署名核对最近 {len(papers)} 篇公开论文')
