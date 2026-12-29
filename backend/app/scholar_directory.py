"""学者检索按本人署名筛选，在分页之后批量读取公开作品。"""
from collections import Counter, defaultdict

from pydantic import BaseModel
from sqlalchemy import func, select


class WorkExample(BaseModel):
    id: str
    title: str
    year: int | None
    synthetic: bool


class ScholarHit(BaseModel):
    id: str
    name: str
    count: int
    institutions: list[str]
    fields: list[str]
    work: WorkExample | None


def contributions(t, public_condition, db):
    """仅使用可见的原始署名。门户展示申请不能给其他人增加署名机构。"""
    rel, work, portal, req = (t[k] for k in (
        'achievement_scholar', 'achievement', 'scholar_portal', 'portal_request'))
    query = (select(rel.c.scholar_id)
             .select_from(rel.join(work, work.c.id == rel.c.achievement_id))
             .where(public_condition(t, reader=db)))
    if db.scalar(select(req.c.id).where(req.c.status == 'APPROVED', req.c.kind == 'REMOVE').limit(1)):
        latest = (select(func.max(req.c.id)).where(req.c.status == 'APPROVED')
                  .group_by(req.c.portal_id, req.c.achievement_id))
        removed = (select(req.c.achievement_id).select_from(req.join(portal))
                   .where(req.c.id.in_(latest), req.c.kind == 'REMOVE',
                          portal.c.scholar_id == rel.c.scholar_id).correlate(rel))
        query = query.where(rel.c.achievement_id.not_in(removed))
    return query


def matched_ids(db, statement):
    # 先解析维度名称，让 MySQL 能直接按机构、领域外键查询。宽泛关键词仍走完整子查询。
    ids = db.scalars(statement.limit(513)).all()
    return ids if len(ids) <= 512 else statement


def matching_people(db, query, person, t, signed, institution, field):
    rel, link, org, work, topic = (t[k] for k in (
        'achievement_scholar', 'contribution_institution', 'institution', 'achievement', 'research_field'))
    if institution:
        ids = matched_ids(db, select(org.c.id).where(
            org.c.active.is_(True), org.c.name.contains(institution, autoescape=True)))
        # 两种署名存储独立查找，避免把合作者的单位算给本人。
        direct = signed.where(rel.c.institution_id.in_(ids))
        multiple = signed.join(link, link.c.contribution_id == rel.c.id).where(link.c.institution_id.in_(ids))
        # 去重后再关联候选人，避免 MySQL 对全库每位学者重复执行 UNION 子查询。
        matched = direct.union(multiple).subquery()
        query = query.join(matched, matched.c.scholar_id == person.c.id)
    if field:
        topics = matched_ids(db, select(topic.c.id).where(topic.c.name.contains(field, autoescape=True)))
        # 先按主领域索引缩小公开成果集，避免通过姓名逐人反查所有作品。
        authors = signed.where(work.c.primary_field_id.in_(topics)).distinct().subquery()
        query = query.join(authors, authors.c.scholar_id == person.c.id)
    return query


def summaries(db, t, signed, rows, institution, field):
    if not rows:
        return []
    rel, link, org, work, topic = (t[k] for k in (
        'achievement_scholar', 'contribution_institution', 'institution', 'achievement', 'research_field'))
    page = signed.where(rel.c.scholar_id.in_([row.id for row in rows]))
    papers = (page.outerjoin(topic, work.c.primary_field_id == topic.c.id)
              .add_columns(work.c.id, work.c.title, work.c.year, work.c.synthetic,
                           topic.c.name.label('topic'), rel.c.author_order, rel.c.is_corresponding_author))
    by_person = defaultdict(dict)
    for paper in db.execute(papers):
        by_person[paper.scholar_id][paper.id] = paper

    affiliations = page.add_columns(rel.c.institution_id).union_all(
        page.join(link, link.c.contribution_id == rel.c.id).add_columns(link.c.institution_id)).subquery()
    names = defaultdict(set)
    for scholar, name in db.execute(select(affiliations.c.scholar_id, org.c.name)
            .select_from(affiliations.join(org, org.c.id == affiliations.c.institution_id))
            .where(org.c.active.is_(True))):
        names[scholar].add(name)

    items = []
    for row in rows:
        works = by_person[row.id].values()
        frequencies = Counter(p.topic for p in works if p.topic)
        # 先展示命中条件，再按领域出现频次、本人署名顺序和年份推荐一项。
        def priority(p):
            return (field.casefold() not in (p.topic or '').casefold(), p.synthetic,
                    -frequencies[p.topic], not (p.author_order == 1 or p.is_corresponding_author),
                    -(p.year or 0), p.id)

        best = min(works, key=priority, default=None)
        items.append(dict(
            id=str(row.id), name=row.name, count=row.n,
            institutions=sorted(names[row.id], key=lambda x: (institution.casefold() not in x.casefold(), x)),
            fields=sorted(frequencies, key=lambda x: (field.casefold() not in x.casefold(), -frequencies[x], x)),
            work=dict(id=str(best.id), title=best.title, year=best.year, synthetic=best.synthetic) if best else None))
    return items
