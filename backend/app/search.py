"""公开成果的筛选与稳定分页。"""
from sqlalchemy import case, cast, func, select, text, union, or_, true
from sqlalchemy.dialects.mysql import BINARY
from sqlalchemy.exc import DBAPIError

from .statistics import discovery_current


def institution_hits(t, keyword):
    rel, link, org = (t[k] for k in ('achievement_scholar', 'contribution_institution', 'institution'))
    names = select(org.c.id).where(org.c.name.contains(keyword.strip(), autoescape=True))
    return select(rel.c.achievement_id).where(or_(
        rel.c.institution_id.in_(names),
        rel.c.id.in_(select(link.c.contribution_id).where(link.c.institution_id.in_(names))),
    ))


def snapshot_available(db, tables):
    if 'search_page' not in tables or db.get_isolation_level() != 'REPEATABLE READ':
        return False
    try:
        return db.scalar(text('SELECT usable FROM search_available')) == 1
    except DBAPIError as exc:
        # 部分恢复、视图失效或不可见时不能依赖快照。其他数据库错误仍需上报。
        if exc.orig.args[0] not in (1142, 1146, 1356, 1449):
            raise
        return False


def snapshot_match(db, columns, keyword):
    # 在同一可重复读快照内探测长行。只要存在溢出便走完整列，避免漏检。
    terms = columns.terms
    if 'short_terms' in columns and db.scalar(select(columns.id).where(columns.short_terms.is_(None)).limit(1)) is None:
        terms = columns.short_terms
    native = terms.contains(keyword, autoescape=True)
    if not keyword.isascii():
        return native
    literal = func.locate(keyword.lower().encode('ascii'), cast(terms, BINARY)) > 0
    return case((columns.ascii_only, literal), else_=native)


def search_achievements(db, tables, public_filter, *, q, achievement_type, field_ids,
                        year, open_access, sort, page, page_size, institution="", source="",
                        secondary_filter=False):
    achievement = tables['achievement']
    authors = tables['achievement_scholar']
    scholars = tables['scholar']
    conditions = [public_filter]
    matching = achievement
    keyword = q.strip()
    # 分隔符不得参与查询，避免题名与作者、相邻作者拼成虚假命中。
    ranked = bool(sort == 'relevance' and keyword)
    if sort == 'relevance' and not ranked:
        sort = 'newest'
    basic = not (institution.strip() or source.strip() or secondary_filter or field_ids
                 or open_access or '\n' in keyword)
    simple = basic and not achievement_type
    base = achievement
    indexed = simple and snapshot_available(db, tables)
    if indexed:
        base = matching = tables['search_page']
        conditions = [snapshot_match(db, base.c, keyword)] if keyword else []
        if ranked:
            # 投影只负责召回，评分仍读取同一事务中的成果原文。
            matching = base.join(achievement, base.c.id == achievement.c.id)
    elif keyword:
        # 先合并命中的成果 ID，避免为每条成果重复查作者，并保留精确计数。
        title_hits = select(achievement.c.id).where(achievement.c.title.contains(keyword, autoescape=True))
        author_hits = (
            select(authors.c.achievement_id).select_from(scholars.join(authors))
            .where(scholars.c.name.contains(keyword, autoescape=True))
        )
        hits = union(title_hits, author_hits).subquery('keyword_hits')
        matching = achievement.join(hits, hits.c.id == achievement.c.id)
    if institution.strip():
        conditions.append(achievement.c.id.in_(institution_hits(tables, institution)))
    if source.strip():
        link, raw, src = (tables[k] for k in ('achievement_source', 'source_record', 'data_source'))
        # 来源名称与许可必须在同一条来源记录上满足。
        allowed = select(link.c.achievement_id).select_from(link.join(raw).join(src)).where(
            src.c.license_status == 'APPROVED', src.c.name.contains(source.strip(), autoescape=True))
        conditions.append(achievement.c.id.in_(allowed))
    if achievement_type:
        conditions.append(achievement.c.achievement_type == achievement_type)
    if field_ids:
        conditions.append(achievement.c.primary_field_id.in_(field_ids))
    if year is not None:
        conditions.append(base.c.year == year)
    if open_access:
        conditions.append(achievement.c.open_access_status == open_access)

    def page_order(columns):
        if ranked:
            return columns.score.desc(), columns.year.desc(), columns.id.asc()
        if sort == 'newest':
            return columns.year.desc(), columns.id.asc()
        return columns.year.is_(None), columns.year.asc(), columns.id.asc()

    offset = (page - 1) * page_size
    candidates = select(base.c.id, base.c.year).select_from(matching).where(*conditions)
    if ranked:
        a = achievement.c
        text_score = case((a.title == keyword, 1.0), (a.title.startswith(keyword, autoescape=True), .85),
                          (a.title.contains(keyword, autoescape=True), .7), else_=.5)
        recent = func.coalesce(func.greatest(0, 1 - func.greatest(0, func.year(func.curdate()) - a.year) / 10), 0)
        complete = sum(case((column.is_not(None), 1), else_=0)
                       for column in (a.year, a.abstract_text, a.primary_field_id, a.canonical_key)) / 4
        link, raw, src = (tables[k] for k in ('achievement_source', 'source_record', 'data_source'))
        approved = (select(func.count(func.distinct(src.c.id))).select_from(link.join(raw).join(src))
                    .where(link.c.achievement_id == a.id, src.c.license_status == 'APPROVED')
                    .correlate(achievement).scalar_subquery())
        # 可用投影中的每条成果至少有一个获批来源。全库只有一个时无需逐条计数。
        if indexed and db.scalar(select(func.count()).select_from(src).where(src.c.license_status == 'APPROVED')) == 1:
            approved = 1
        score = .60 * text_score + .20 * recent + .15 * complete + .05 * func.least(approved, 2) / 2
        candidates = candidates.add_columns(score.label('score'))
    # 分类总量只能来自同一可重复读事务中通过版本校验的快照。
    typed_page = (basic and achievement_type and not keyword and year is None and sort == 'newest'
                  and 'discovery_dimension' in tables and discovery_current(db, tables))
    if typed_page or (simple and not keyword and year is None):
        # 默认列表沿排序索引读取，避免给全部公开成果计算窗口。
        ordered = candidates.prefix_with('STRAIGHT_JOIN', dialect='mysql')
        ids = ordered.order_by(*page_order(base.c)).offset(offset).limit(page_size).subquery()
        rows = db.execute(
            select(achievement).join(ids, ids.c.id == achievement.c.id).order_by(*page_order(ids.c))
        ).all()
        if typed_page:
            dims = tables['discovery_dimension'].c
            total = int(db.scalar(select(func.sum(dims.n)).where(dims.achievement_type == achievement_type)) or 0)
        else:
            total = db.scalar(select(func.count()).select_from(base).where(*conditions))
        return rows, total

    # 窗口强制复用同一份窄命中集。即使翻到空页也能从首行得到精确总数。
    hits = candidates.add_columns(func.count().over().label('matched_count')).cte('matches')
    ids = select(hits).order_by(*page_order(hits.c)).offset(offset).limit(page_size).subquery()
    if not offset:
        rows = db.execute(
            select(achievement, ids.c.matched_count).join(ids, ids.c.id == achievement.c.id)
            .order_by(*page_order(ids.c))
        ).all()
        return rows, rows[0].matched_count if rows else 0

    first = select(hits.c.matched_count).limit(1).subquery()
    rows = db.execute(
        select(achievement, first.c.matched_count)
        .select_from(first.outerjoin(ids, true()).outerjoin(achievement, ids.c.id == achievement.c.id))
        .order_by(*page_order(ids.c))
    ).all()
    if not rows:
        return [], 0
    return (rows if rows[0].id is not None else []), rows[0].matched_count
