# 3 号独立代码审查练习

建议用时 20 分钟。先单独打开本文件，暂时不要看对照报告、历史提交或当前实现。题目来自同一历史版本，请按所给规则审查。题目之间独立，不预设每题都存在问题。无需登录服务器、访问数据库或修改项目。

逐题写下判断及关键代码，给一组能验证判断的输入，分别写出实际和预期结果。需要改动时给出最小补丁，再写一条防止误伤正常业务的测试。先保存个人初稿，之后才看参考答案。

## 题一　归属纠正

机构编号为正整数或缺失。原学者、原始署名与目标学者中，已知机构相互矛盾时禁止保存，缺失本身不构成冲突。假设其他约束均已满足。

portal_resolution.py L60–66

```python
    old, new = people[previous], people[portal.scholar_id]
    if old.orcid or new.name.strip().casefold() != author.raw_name.strip().casefold():
        raise HTTPException(409, '原学者已有 ORCID 或原始姓名与申请人不符，需另行核查')
    if new.institution_id and any(org and org != new.institution_id for org in
                                  (author.institution_id, old.institution_id)):
        raise HTTPException(409, '署名机构不一致，需另行核查')
    save_correction(db, t, row.id, work, author, new.id, actor)
```

## 题二　候选分档

输入是 0 到 1 的有限评分和布尔冲突标记。存在冲突一律人工复核。无冲突时，0.75 以下独立建档，0.90 及以上自动关联，中间区间转人工。

matching.py L26–29

```python
def decision(score, conflict=False):
    if conflict:
        return 'review'
    return 'auto' if score >= .90 else 'review' if score >= .75 else 'independent'
```

## 题三　展示申请

同一门户、同一成果、同一操作只能有一份未办结的 ADD、REMOVE 或 CORRECT 申请。NEW 没有目标编号，允许同时提交不同线索。同一请求键原样重发应返回原回执，换内容应拒绝。假设鉴权、门户锁和 unfinished 均正确。

portal_requests.py L101–116

```python
        with mutation() as db:
            portal = auth.require_portal_access(portal_id, identity, db, lock=True)
            previous = db.execute(ticket_query(t).where(r.c.applicant_id == identity.id,
                                  r.c.request_key == payload.request_key)).first()
            if previous:
                if previous.portal_id != portal_id or any(getattr(previous, k) != v for k, v in payload.model_dump().items()):
                    raise HTTPException(409, '请求编号已用于其他申请')
                return view(previous)
            version = validate(db, t, portal, payload.kind, payload.achievement_id)
            if db.scalar(select(exists().where(r.c.portal_id == portal_id, unfinished(t),
                         r.c.status.in_(['PENDING', 'ACCEPTED']),
                         r.c.kind == payload.kind, r.c.achievement_id == payload.achievement_id,
                         r.c.evidence == payload.evidence))):
                raise HTTPException(409, '相同申请正在审核')
            key = db.execute(insert(r).values(portal_id=portal_id, applicant_id=identity.id,
                             target_version=version, **payload.model_dump())).inserted_primary_key[0]
```

## 题四　成果关联

对达到复核线的候选，若署名无法逐人区分，不应自动关联。允许同名的不同作者。norm 统一大小写并去掉标点和空格，完全相同的非空字符串相似度为 1。使用题二的 decision(score, bool(reasons))，不考虑其他外部拦截。输入年份有效。

registry.py L81–86

```python
def facts(entry):
    people = entry.contributors
    return dict(title=quality.normalize_title(entry.title), year=entry.year, key=entry.key(), venue=entry.venue,
                abstract=entry.abstract, names=[p.name for p in people],
                orcids={norm(p.name): p.orcid for p in people if p.orcid},
                institutions={norm(p.name): norm(p.institution) for p in people if p.institution})
```

matching.py L32–56

```python
def compare(left, right):
    title = similarity(left['title'], right['title'])
    authors = {norm(n) for n in left['names']} - {''}
    other = {norm(n) for n in right['names']} - {''}
    overlap = len(authors & other) / max(1, len(authors | other))
    gap = abs(left['year'] - right['year']) if right['year'] else None
    year = {0: 1, 1: .6}.get(gap, 0)
    source = similarity(left['venue'], right['venue'])
    strong = left['key'] and left['key'] == right['key']
    abstract = 0 if strong else similarity(left['abstract'], right['abstract'])
    score = 1.0 if strong else round(.45*title + .25*overlap + .1*year + .1*source + .1*abstract, 10)
    reasons = []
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
```

## 独立作答表

审查人 ______　日期 ______　开始 ______　结束 ______　是否已看过相关修复 ______

| 题号 | 符合 / 不符合及依据 | 输入、实际与预期 | 最小改动或保留理由 | 另一条回归与预期 |
|---|---|---|---|---|
| 一 | | | | |
| 二 | | | | |
| 三 | | | | |
| 四 | | | | |

请将自己拟定的代码差异写在下方，标明题号。未执行的测试标记为“预期”。

```diff

```

## 封存初稿后再填

| 题号 | 本人发现而模型遗漏 | 模型发现而本人遗漏 | 最终采用的判断与理由 | 实际验证结果 |
|---|---|---|---|---|
| 一 | | | | |
| 二 | | | | |
| 三 | | | | |
| 四 | | | | |

历史代码练习可作为独立审查过程记录。若已有先验知识请如实注明。人工修改案例还需本人实际修改的差异、原始版本及运行记录，不要重复提交已合入的修复。
