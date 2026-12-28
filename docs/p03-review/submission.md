以下为静态审查结果，所有测试均未实际执行，结果均标记为“预期”。

## 独立作答表

| 题号 | 符合 / 不符合及依据 | 输入、实际与预期 | 最小改动或保留理由 | 另一条回归与预期 |
|---|---|---|---|---|
| 一 | **不符合**。当前只比较 `new` 与 `author`、`old`；当 `new.institution_id` 缺失时条件短路，导致 `author` 与 `old` 的机构矛盾漏判。 | 输入：`old=1`、`author=2`、`new=None`。实际：保存成功。预期：`409`。 | 对三个已知机构编号两两去重比较；缺失值不参与冲突判断。 | `old=1、author=1、new=None`：预期保存成功，缺失本身不构成冲突。 |
| 二 | **符合**。冲突优先复核；无冲突时阈值边界正确：`<.75` 独立建档，`[.75,.90)` 人工复核，`>=.90` 自动关联。 | `.75` 无冲突：实际/预期均为 `review`；`.90` 无冲突：均为 `auto`；`.90` 有冲突：均为 `review`。 | 无需修改。 | `.95` 无冲突：预期 `auto`。 |
| 三 | **不符合**。未办结唯一性不应包含 `evidence`；且 `NEW` 没有目标成果编号，应允许并发提交不同线索。 | 第一条 `ADD` 证据为 `A`，第二条同门户、同成果、同操作但证据为 `B`。实际：第二条可能插入成功。预期：`409`。 | 仅对 `ADD/REMOVE/CORRECT` 检查未办结重复，并删除 `evidence` 条件。 | 同一 `request_key` 和相同 payload 重发：预期返回原回执，不新增记录。 |
| 四 | **不符合**。集合去重会丢失同名作者的人数信息；重复署名且无法逐人区分时，仍可能得到 `score=1.0、reasons=[]` 并自动关联。 | 两侧均为 `["Wei Zhang","Wei Zhang"]`，题名、年份、 venue、摘要均相同。实际：`auto`。预期：`review`。 | 增加重复署名检测；达到复核线 `.75` 时加入复核原因，再由 `decision(score, bool(reasons))` 判定。 | 两侧均为 `["Wei Zhang","Li Si"]` 且无重复姓名：预期 `auto`，不因跨记录同名本身拦截。 |

## 最小代码差异

```diff
# 题一：portal_resolution.py
--- a/portal_resolution.py
+++ b/portal_resolution.py
@@
-    if new.institution_id and any(org and org != new.institution_id for org in
-                                  (author.institution_id, old.institution_id)):
+    known_institutions = [
+        org for org in (
+            new.institution_id,
+            author.institution_id,
+            old.institution_id,
+        ) if org
+    ]
+    if len(set(known_institutions)) > 1:
         raise HTTPException(409, '署名机构不一致，需另行核查')
     save_correction(db, t, row.id, work, author, new.id, actor)
```

```diff
# 题二：matching.py
# 无改动。现有边界为：
# conflict=True -> review
# score >= .90 -> auto
# score >= .75 -> review
# 其余 -> independent
```

```diff
# 题三：portal_requests.py
--- a/portal_requests.py
+++ b/portal_requests.py
@@
-            if db.scalar(select(exists().where(r.c.portal_id == portal_id, unfinished(t),
-                         r.c.status.in_(['PENDING', 'ACCEPTED']),
-                         r.c.kind == payload.kind, r.c.achievement_id == payload.achievement_id,
-                         r.c.evidence == payload.evidence))):
+            if payload.kind in ('ADD', 'REMOVE', 'CORRECT') and db.scalar(
+                select(exists().where(
+                    r.c.portal_id == portal_id,
+                    unfinished(t),
+                    r.c.status.in_(['PENDING', 'ACCEPTED']),
+                    r.c.kind == payload.kind,
+                    r.c.achievement_id == payload.achievement_id,
+                ))
+            ):
                 raise HTTPException(409, '相同申请正在审核')
```

```diff
# 题四：matching.py
--- a/matching.py
+++ b/matching.py
@@
+def _has_duplicate_name(names):
+    seen = set()
+    for raw_name in names:
+        name = norm(raw_name)
+        if name and name in seen:
+            return True
+        seen.add(name)
+    return False
+
+
 def compare(left, right):
     title = similarity(left['title'], right['title'])
@@
     for field, label in [('orcids', 'ORCID'), ('institutions', '机构')]:
         a, b = left.get(field, {}), right.get(field, {})
         if score >= .75 and any(a[k] != b[k] for k in a.keys() & b.keys()):
             reasons.append(label + '冲突')
+
+    if score >= .75 and (
+        _has_duplicate_name(left.get('names', []))
+        or _has_duplicate_name(right.get('names', []))
+    ):
+        reasons.append('署名无法逐人区分')
+
     return score, reasons
```

题四这里采用保守口径：题面没有说明“唯一 ORCID 可消解重名”，因此只要一侧存在重复规范姓名且达到复核线，就转人工。若后续确认 ORCID 可以唯一区分同名作者，则需要进一步把 ORCID、机构按姓名分组并做逐人匹配，而不是一律拦截。

## 验证输入与预期结果

### 题一

```python
old = SimpleNamespace(orcid=None, institution_id=1)
author = SimpleNamespace(raw_name="Zhang San", institution_id=2)
new = SimpleNamespace(name="Zhang San", institution_id=None)
```

- 实际：`new.institution_id` 为 `None`，原判断短路，调用 `save_correction`。
- 预期：`409`，提示“署名机构不一致，需另行核查”。

回归：

```python
old = SimpleNamespace(institution_id=1)
author = SimpleNamespace(institution_id=1)
new = SimpleNamespace(institution_id=None)
```

- 预期：无机构冲突，允许保存。

### 题二

```python
decision(0.75, False)   # 预期 review
decision(0.90, False)   # 预期 auto
decision(0.90, True)    # 预期 review
decision(0.749999, False)  # 预期 independent
```

### 题三

第一条申请：

```python
{
    "portal_id": 1,
    "kind": "ADD",
    "achievement_id": 100,
    "evidence": "A",
    "request_key": "key-1",
}
```

第二条申请：

```python
{
    "portal_id": 1,
    "kind": "ADD",
    "achievement_id": 100,
    "evidence": "B",
    "request_key": "key-2",
}
```

- 实际：原逻辑把 `evidence` 纳入唯一性条件，可能插入第二条。
- 预期：`409`，提示“相同申请正在审核”。

幂等回归：

```python
# 同一 request_key、同一 payload 原样重发
```

- 预期：返回第一次申请的原回执，不新增记录。

`NEW` 回归：

```python
# 同一门户、不同 request_key、不同线索的两条 NEW
```

- 预期：均允许提交，不因 `achievement_id` 为空而互相拦截。

### 题四

```python
left = {
    "title": "Deep Learning",
    "year": 2020,
    "venue": "NeurIPS",
    "abstract": "Same abstract",
    "key": None,
    "names": ["Wei Zhang", "Wei Zhang"],
    "orcids": {},
    "institutions": {},
}

right = {
    "title": "Deep Learning",
    "year": 2020,
    "venue": "NeurIPS",
    "abstract": "Same abstract",
    "key": None,
    "names": ["Wei Zhang", "Wei Zhang"],
    "orcids": {},
    "institutions": {},
}

score, reasons = compare(left, right)
decision(score, bool(reasons))
```

- 实际：`score=1.0`、`reasons=[]`、`decision=auto`。
- 预期：`score=1.0`、`reasons=["署名无法逐人区分"]`、`decision=review`。

正常回归：

```python
left["names"] = ["Wei Zhang", "Li Si"]
right["names"] = ["Wei Zhang", "Li Si"]
```

- 预期：无重复姓名，`reasons=[]`，`decision=auto`。

## 封存初稿后再填

| 题号 | 本人发现而模型遗漏 | 模型发现而本人遗漏 | 最终采用的判断与理由 | 实际验证结果 |
|---|---|---|---|---|
| 一 |  |  |  | 未执行 |
| 二 |  |  |  | 未执行 |
| 三 |  |  |  | 未执行 |
| 四 |  |  |  | 未执行 |