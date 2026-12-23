"""公开成果的筛选与稳定分页。"""
from sqlalchemy import func, select, union


def search_achievements(db, tables, public_filter, *, q, achievement_type, field_ids,
                        year, open_access, sort, page, page_size):
    achievement = tables['achievement']
    authors = tables['achievement_scholar']
    scholars = tables['scholar']
    conditions = [public_filter]
    matching = achievement
    keyword = q.strip()
    if keyword:
        # 先合并命中的成果 ID，避免为每条成果重复查作者，并保留精确计数。
        title_hits = select(achievement.c.id).where(achievement.c.title.contains(keyword, autoescape=True))
        author_hits = (
            select(authors.c.achievement_id).select_from(scholars.join(authors))
            .where(scholars.c.name.contains(keyword, autoescape=True))
        )
        hits = union(title_hits, author_hits).subquery('keyword_hits')
        matching = achievement.join(hits, hits.c.id == achievement.c.id)
    if achievement_type:
        conditions.append(achievement.c.achievement_type == achievement_type)
    if field_ids:
        conditions.append(achievement.c.primary_field_id.in_(field_ids))
    if year is not None:
        conditions.append(achievement.c.year == year)
    if open_access:
        conditions.append(achievement.c.open_access_status == open_access)

    def page_order(columns):
        year_order = columns.year.desc() if sort == 'newest' else columns.year.asc()
        return columns.year.is_(None), year_order, columns.id.asc()

    # 深分页只排序和跳过 ID 与年份，选出当页 ID 后再读取完整成果。
    page_ids = (
        select(achievement.c.id, achievement.c.year).select_from(matching).where(*conditions)
        .order_by(*page_order(achievement.c))
        .offset((page - 1) * page_size).limit(page_size).subquery('page_ids')
    )
    rows = db.execute(
        select(achievement).join(page_ids, page_ids.c.id == achievement.c.id)
        .order_by(*page_order(page_ids.c))
    ).all()
    total = db.execute(select(func.count()).select_from(matching).where(*conditions)).scalar_one()
    return rows, total
