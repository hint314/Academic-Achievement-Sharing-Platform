"""公开成果的筛选与稳定分页。"""
from sqlalchemy import exists, func, or_, select


def search_achievements(db, tables, public_filter, *, q, achievement_type, field_ids,
                        year, open_access, sort, page, page_size):
    achievement = tables['achievement']
    authors = tables['achievement_scholar']
    scholars = tables['scholar']
    conditions = [public_filter]
    keyword = q.strip()
    if keyword:
        author_match = exists(
            select(authors.c.id).select_from(authors.join(scholars))
            .where(authors.c.achievement_id == achievement.c.id,
                   scholars.c.name.contains(keyword, autoescape=True))
        )
        conditions.append(or_(achievement.c.title.contains(keyword, autoescape=True), author_match))
    if achievement_type:
        conditions.append(achievement.c.achievement_type == achievement_type)
    if field_ids:
        conditions.append(achievement.c.primary_field_id.in_(field_ids))
    if year is not None:
        conditions.append(achievement.c.year == year)
    if open_access:
        conditions.append(achievement.c.open_access_status == open_access)

    order = achievement.c.year.desc() if sort == 'newest' else achievement.c.year.asc()
    rows = db.execute(
        select(achievement).where(*conditions)
        .order_by(achievement.c.year.is_(None), order, achievement.c.id.asc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    total = db.execute(select(func.count()).select_from(achievement).where(*conditions)).scalar_one()
    return rows, total
