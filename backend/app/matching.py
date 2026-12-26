"""只在同类型、相近年份的候选集内计算相似度，缺失证据不计为相同。"""
import re
import unicodedata
from collections import Counter
from math import sqrt

from sqlalchemy import select


def norm(text):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', text or '').casefold())


def similarity(left, right):
    a, b = norm(left), norm(right)
    if not a or not b:
        return 0
    if a == b:
        return 1
    # 双字词频余弦同时适用于未分词中文和拉丁字母题名。
    x, y = (Counter(zip(v, v[1:])) for v in (a, b))
    denom = sqrt(sum(n*n for n in x.values()) * sum(n*n for n in y.values()))
    return sum(n*y[k] for k, n in x.items())/denom if denom else 0


def decision(score, conflict=False):
    if conflict:
        return 'review'
    return 'auto' if score >= .90 else 'review' if score >= .75 else 'independent'


def compare(left, right):
    title = similarity(left['title'], right['title'])
    authors = {norm(n) for n in left['names']} - {''}
    other = {norm(n) for n in right['names']} - {''}
    overlap = len(authors & other) / max(1, len(authors | other))
    gap = abs(left['year'] - right['year']) if left['year'] and right['year'] else None
    year = {0: 1, 1: .6}.get(gap, 0)
    source = similarity(left['venue'], right['venue'])
    strong = left['key'] and left['key'] == right['key']
    abstract = 0 if strong else similarity(left['abstract'], right['abstract'])
    score = 1.0 if strong else round(.45*title + .25*overlap + .1*year + .1*source + .1*abstract, 10)
    reasons = []
    # 姓名是证据字典的键，同名署名会丢失一对一关系，强编号也不能消除歧义。
    if score >= .75 and (len(authors) != len(left['names']) or len(other) != len(right['names'])):
        reasons.append('同名或无效署名需核对')
    if strong and (title < .75 or not year or (authors and other and not overlap)):
        reasons.append('同编号来源冲突')
    if title >= .9 and authors and other and overlap < .2:
        reasons.append('作者冲突')
    if left['key'] and right['key'] and left['key'] != right['key'] and score >= .75:
        reasons.append('稳定编号冲突')
    if not strong and score >= .9 and (not year or overlap < 1 or title < .95):
        reasons.append('年份、姓名或题名需核对')
    for field, label in [('orcids', 'ORCID'), ('institutions', '机构')]:
        a, b = left.get(field, {}), right.get(field, {})
        if score >= .75 and any(a[k] != b[k] for k in a.keys() & b.keys()):
            reasons.append(label + '冲突')
    return score, reasons


def paper_keys(db, papers, keys):
    """按论文强标识批量定位，保留未公开及已合并记录的唯一键保护。"""
    if not keys:
        return {}
    return dict(db.execute(select(papers.c.canonical_key, papers.c.id).where(
        papers.c.achievement_type == 'paper', papers.c.canonical_key.in_(keys))).all())


def candidate(db, t, kind, data, synthetic, *, exact_only=False):
    a = t['achievement']
    key = data['key'] if kind != 'award' else None
    stmt = select(a).where(a.c.achievement_type == kind, a.c.synthetic == synthetic,
                           a.c.publication_status == 'PUBLISHED', a.c.merged_into_id.is_(None))
    exact = db.execute(stmt.where(a.c.canonical_key == key)).first() if key else None
    if exact_only and not exact:
        return None
    # 即使有强标识，也先做冲突检查。标题前缀只用于缩小弱标识比较范围。
    # 旧批次允许缺失年份，不能对空值做减法或给年份相似度加分。
    year = data['year']
    years = a.c.year.between(year-1, year+1) if year else a.c.year.is_(None)
    rows = [exact] if exact else db.execute(stmt.where(
        years,
        a.c.title.startswith(data['title'][:4], autoescape=True)).order_by(a.c.id).limit(101)).all()
    results = []
    for row in rows:
        details = row.type_details or {}
        score, reasons = compare(dict(data, key=key), dict(title=row.title, year=row.year, names=row.source_author_names or [],
            key=row.canonical_key if kind != 'award' else None, venue=details.get('journal_or_conference') or details.get('registry_venue'),
            abstract=row.abstract_text, orcids=details.get('orcids', {}), institutions=details.get('institutions', {})))
        if score >= .75 or reasons:
            results.append((score, row.id, reasons, row.version, row.manual_protections))
    if not results:
        return None
    score, target, reasons, version, protected = max(results, key=lambda x: (x[0], -x[1]))
    if len(results) > 1 or len(rows) > 100 or protected:
        reasons.append('多候选、候选超限或已有人工保护')
    return dict(target=target, score=round(score, 4), conflicts=reasons, target_version=str(version),
                decision=decision(score, bool(reasons)))
