"""隔离比较检索条件，始终沿用公开可见性，检查全部有序 ID 一致性。"""
from pathlib import Path
import sys
import time

from sqlalchemy import exists, or_, select, union

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.db import engine, tables
from app.main import public_condition


def compare(db, t, keyword):
    a, link, scholar = (t[k] for k in ('achievement', 'achievement_scholar', 'scholar'))
    title = a.c.title.contains(keyword, autoescape=True)
    name = scholar.c.name.contains(keyword, autoescape=True)
    query = (select(a.c.id).where(public_condition(t))
             .order_by(a.c.year.is_(None), a.c.year.desc(), a.c.id.asc()))
    by_author = select(link.c.achievement_id).select_from(link.join(scholar)).where(name)
    old = query.where(or_(title, exists(by_author.where(link.c.achievement_id == a.c.id))))
    hits = union(select(a.c.id).where(title), by_author).subquery()
    new = query.join(hits, hits.c.id == a.c.id)
    rows = []
    times = []
    for stmt in (old, new):
        start = time.monotonic()
        rows.append(db.execute(stmt).scalars().all())
        times.append(round((time.monotonic() - start) * 1000))
    if rows[0] != rows[1]:
        raise RuntimeError('检索结果和排序不一致')
    return len(rows[0]), times


if __name__ == '__main__':
    t = tables()
    with engine().connect() as conn:
        for word in ['information', 'network', 'learning', 'model', 'data', 'wang']:
            print(word, *compare(conn, t, word))
