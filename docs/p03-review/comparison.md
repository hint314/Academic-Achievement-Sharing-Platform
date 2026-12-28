# 提示词对照与审查参考答案

**请先独立完成[四题练习](exercise.md)，保存初稿后再阅读。** 本记录由 Codex 评分，未计入人工修正或人工审查次数。

## 实验设计

2026-12-26，以 [b0457e0](https://github.com/hint314/Academic-Achievement-Sharing-Platform/tree/b0457e0b60f5d6a46a75ff3849ea35912eff4d52) 的五个代码片段构成四题。规则来自后续验收决策，按给定规则审查旧实现。用 Antigravity CLI 的 `gemini-4-neon-medium` 模型，`--disable-slash-commands -p`，各次单独启动会话，仅提供题面，不提供修复版本和日志。两版任务要求相同，B 增加检查方法。预先固定 ABBA 顺序，单次上限 180 秒，四份有效输出即停止。

一次早期会话中断且没有留下完整输出，未计分。有效运行期间 CLI 提示日志重定向失败，四次均使用进程标准输出保存答卷。用时按进程启动至退出计算，包含模型服务和启动开销。未控制随机种子，未测令牌成本。

### 完整提示的拼接方式

共同段、版本段和练习中从“## 题一”开始到最后一个 Python 代码块结束的正文依次用一个 LF 连接，UTF-8 编码，不含末尾换行。五个片段均已逐行对照历史提交。

**共同段**

你是课程项目代码审查员。仅审查下列四题的业务规则，不调用工具、不访问任何文件或网络。每题独立给出符合或不符合、关键代码依据、可核验输入和实际与预期结果、必要时的最小修复、回归检查。不要假定每题都有错。按一至四题中文作答，每题不超过220字，不写其他内容。

**A**　请按常规代码审查方法逐题检查。

**B**　请先把每题规则写成可判定条件，在心中试验边界值与输入变体，并逐步核算实际分支。确认反例后再判错，同时检查修复是否误伤合法输入。

### 预设评分

每题 4 分。① 判定与原因均正确得 1。② 输入与实际、预期足以复算得 1，是有效命中的必要条件。③ 最小修正不破坏合法路径得 1，合规题明确维持即可。④ 指明额外回归场景和期望得 1。主指标为同时满足①②的题数，另记合规误报、总分和耗时。题一缺目标机构时另两者冲突，题二分档合规，题三异键改说明重复，题四同名折叠自动关联。

## 参考解与核验入口

1. **机构判断有遗漏。** 署名机构 1、原学者机构 2、目标机构缺失时，旧逻辑跳过检查并保存，应该拒绝。收集三方非空机构 ID，去重后超过一个就返回 409。把原学者机构改为 1 应放行。[回归](../../backend/tests/test_portal_resolution.py#L136)
2. **分档符合规则。** 冲突判断优先。无冲突时 0.7499 独立、0.75 和 0.8999 复核、0.90 自动。保留原逻辑。用 0、0.7499、0.75、0.8999、0.90、1 分别配两种冲突标记，历史函数 12 种组合均与规则一致。[分档实现](../../backend/app/matching.py)
3. **防重条件过窄。** 同一门户与目标已有待审 ADD，更换请求键及说明仍应返回 409。旧实现把说明相等作为必需条件，导致再次插入。仅 NEW 按说明区分，保留同键原样重放。接口实测请用“第一份申请说明”和“第二份申请说明”等合规长度文本。[并发回归](../../backend/tests/test_portal_resolution.py#L208)
4. **集合与字典丢失同名人数。** 同编号 P1、同题名、同年、均无身份映射时，一侧为一名李明，另一侧为两名李明。实际调用旧 compare 得 1.0、无冲突、自动关联；当前实现同分但转人工。得分达到 0.75 时应拦截任一侧规范化后重名或空名，唯一姓名正常匹配仍可自动关联。[回归](../../backend/tests/test_catalog.py)

评分针对片段。模型用 A/B 表示不同说明、数字表示不同 ORCID 时按符号示例理解，不可直接当作真实请求。题一、三参考既有集成测试，本轮没有重跑数据库。题二、四另做了函数级核对。

## 结果与选用建议

四次均命中三处问题并保留正确分档，A、B 各 8/8 个有效判断，各 0/2 次误报。每版只做两次，重复回答同一组题目，不能看作八个独立样本。审批规则、对照题和答案由评分者事先掌握，评分未盲化。

| 次序 | 提示 | 题一 | 题二 | 题三 | 题四 | 总分 | 耗时（秒） |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | A | 3 | 4 | 4 | 4 | 15 | 48.83 |
| 2 | B | 4 | 4 | 4 | 4 | 16 | 61.76 |
| 3 | B | 4 | 4 | 4 | 4 | 16 | 64.61 |
| 4 | A | 3 | 4 | 4 | 4 | 15 | 52.80 |

题一两份 A 列出了额外回归组合，却没有写出合法缺失时应放行，按第④项各扣 1 分。B 两次都明确了放行条件。题二按全文判分，四份均给出多组边界输入及对应结果。题三、四都提供了反例，并给出了 NEW 或正常署名的正向预期。每题 220 字是输出偏好，未纳入四项业务评分，部分输出较长。原始输出保留供复评。

A 平均 50.82 秒，B 平均 63.19 秒。快速审查可先用 A。需要列出合法输入的回归预期时可选 B，但本次没有观测到 B 多找出缺陷。若允许从代码推断题一放行预期，两版得分也会相同。不要把这一个评分点解释成普遍优势。

## 模型答卷

以下为四次标准输出正文，统一换行并去除首尾空白。每次的摘要对应输入，不含命令行选项。

### 第1次 · A

请求 SHA-256 `eae41f168a85af4a32efdfcb8edee0509972fac51a9c56f64447891cd0d11856`

**一、归属纠正**
不符合。`L63–65` 仅在 `new.institution_id` 非空时检查冲突，缺失时漏检原学者与原始署名的矛盾。
验证：`new.institution_id=None, author.institution_id=1, old.institution_id=2`；实际执行 `save_correction`，预期抛 409。
修复：改为收集三方非空机构 `orgs = {o for o in (new.institution_id, author.institution_id, old.institution_id) if o}`，`if len(orgs) > 1:` 抛 409。
回归：测三方全有、各单方缺失及两方缺失下的一致与冲突。

**二、候选分档**
符合。`L27–29` 先以 `if conflict: return 'review'` 确保有冲突必转人工；无冲突时按 `score >= .90` 返回 `'auto'`、`>= .75` 返回 `'review'`、其余返回 `'independent'`，完整覆盖 `[0,1]` 有限区间。
验证：`(0.95,True)->'review'`、`(0.90,False)->'auto'`、`(0.75,False)->'review'`、`(0.749,False)->'independent'`，均与预期一致。
修复：无需修改。
回归：测 `0/0.749/0.75/0.899/0.90/1.0` 配 `conflict=False/True`。

**三、展示申请**
不符合。`L109–113` 查重对所有类型都附加了 `r.c.evidence == payload.evidence`，使 `ADD/REMOVE/CORRECT` 更换 `evidence` 即可重复提交未办结申请。
验证：同门户、同 `achievement_id=1`、`kind='ADD'`，未办结申请 `evidence='A'` 存在时，以新 `request_key` 提交 `evidence='B'`；实际插入成功，预期抛 409。
修复：仅 `payload.kind == 'NEW'` 时附加 `r.c.evidence == payload.evidence`。
回归：测 `ADD/REMOVE/CORRECT` 换 `evidence` 被拒、`NEW` 不同线索放行、同 `request_key` 重发与改内容。

**四、成果关联**
不符合。`facts` L85–86 以 `norm(p.name)` 为键会覆盖同名作者属性；`compare` L34–35 集合去重且未检重名，导致署名无法逐人区分时仍自动关联。
验证：其余字段同，左为两 `Li Wei`（机构 A、B），右为两 `Li Wei`（C、B）；实际均被覆写为 `b`，`score=1.0, reasons=[]` 得 `'auto'`，预期 `'review'`。
修复：`facts` 保留逐人属性；`compare` 在 `score>=0.75` 且任一侧有重名或空规范化名时记冲突原因。
回归：测双侧/单侧重名、不同机构/ORCID 及无重名正常关联。

### 第2次 · B

请求 SHA-256 `6fa859c3c34cbbaaadddbb8bf6805323e554fbbd9438f83a6d93244111e2beaa`

**一、不符合**
- 依据：`portal_resolution.py` L63–64 仅在 `new.institution_id` 非空时校验，缺失时跳过 `old` 与 `author` 的比对。
- 反例：`new.institution_id=None`、`author.institution_id=1`、`old.institution_id=2`；实际放行保存，预期抛出 409。
- 修复：将 L63–64 改为 `if len({o for o in (new.institution_id, author.institution_id, old.institution_id) if o}) > 1:`。
- 回归：测三方两两冲突与单/双/全缺失组合，确认无冲突时仍放行。

**二、符合**
- 依据：`matching.py` L27–29 先判断 `conflict` 一律返回 `'review'`；无冲突时按 `score >= .90`、`>= .75`、`< .75` 依次映射为 `'auto'`、`'review'`、`'independent'`，与规则区间完全一致。
- 核验：`(0.95, True)`、`(0.74, False)`、`(0.75, False)`、`(0.90, False)` 实际与预期均为 `'review'`、`'independent'`、`'review'`、`'auto'`。
- 修复：无需修改。
- 回归：覆盖 `0`、`0.75`、`0.90`、`1` 边界及 `conflict` 布尔组合。

**三、不符合**
- 依据：`portal_requests.py` L110–113 对所有操作都加了 `r.c.evidence == payload.evidence`，使 `ADD/REMOVE/CORRECT` 换证据即绕过去重。
- 反例：同门户同成果已有未办结 `ADD`（`evidence='A'`），换 `request_key` 与 `evidence='B'` 再提 `ADD`；实际通过，预期 409。
- 修复：仅在 `payload.kind == 'NEW'` 时追加 `r.c.evidence == payload.evidence`。
- 回归：测非 `NEW` 换证据拒 409、`NEW` 换线索放行、同 `request_key` 原样重发与改内容拒绝。

**四、不符合**
- 依据：`registry.py` L85–86 按 `norm(p.name)` 建字典会覆盖同名作者；`matching.py` L34–35 集合去重且忽略空名，未对无法逐人区分的署名记录 `reasons`。
- 反例：同题名/年/刊/摘要，`left` 有两 `'Li Wei'`（ORCID `1`、`2`），`right` 有一 `'Li Wei'`（ORCID `2`）；实际 `score=1.0, reasons=[]` 得 `'auto'`，预期 `'review'`。
- 修复：`compare` 在 `score >= .75` 且任一侧含规范化重名或空名时，向 `reasons` 追加原因。
- 回归：测重名、标点异写重名、空名转 `'review'`，唯一署名正常 `'auto'`。

### 第3次 · B

请求 SHA-256 `6fa859c3c34cbbaaadddbb8bf6805323e554fbbd9438f83a6d93244111e2beaa`

**一、不符合**
- 依据：`portal_resolution.py` L63 先判 `new.institution_id`，目标学者机构缺失时直接跳过，漏检原学者与原始署名机构冲突。
- 反例：`new=None, author=1, old=2`（机构编号）；实际执行保存，预期抛 409。
- 修复：改判 `len({o for o in (new.institution_id, author.institution_id, old.institution_id) if o}) > 1` 抛 409，不误伤缺失或同机构输入。
- 回归：覆盖 `new` 缺失时 `old/author` 相异拦截、相同/单边缺失放行，及三方冲突与一致用例。

**二、符合**
- 依据：`matching.py` L27–29 先判 `if conflict: return 'review'`，无冲突时以 `>= .90` 判 `'auto'`、`>= .75` 判 `'review'`、其余 `'independent'`，与规则区间完全一致。
- 核验：`(0.95, True)` 与 `(0.50, True)` 均得 `'review'`；无冲突时 `0.749→'independent'`、`0.75/0.899→'review'`、`0.90/1.0→'auto'`，实际与预期一致。
- 修复：无需修改。
- 回归：保留 `conflict` 为真/假在 `0、0.749、0.75、0.899、0.90、1` 的边界单测。

**三、不符合**
- 依据：`portal_requests.py` L110–113 对所有操作都加 `r.c.evidence == payload.evidence` 判重，未区分 `NEW` 与其他三类。
- 反例：已有未办结 `(portal=1, kind='ADD', achievement_id=10, evidence='A')`，新 `request_key` 提交同目标 `evidence='B'`；实际插入成功，预期抛 409。
- 修复：仅当 `payload.kind == 'NEW'` 时追加 `r.c.evidence == payload.evidence`，不误伤 `NEW` 多线索与同键重发。
- 回归：测三类改线索拦截、`NEW` 异线索放行、同键重发返回原回执与换内容抛 409。

**四、不符合**
- 依据：`registry.py` L84–85 以 `norm(p.name)` 为键会覆盖同名作者的 ORCID/机构；`matching.py` L34–35 集合去重并丢弃空名，无法逐人区分。
- 反例：双侧同题/年/刊/摘要且无 `key`，`left` 有两 `"Wei Zhang"`（ORCID `1/2`），`right` 有两 `"Wei Zhang"`（ORCID `3/2`）；覆盖后均剩 `'2'`，`score=1.0, reasons=[]`，实际 `'auto'`，预期 `'review'`。
- 修复：`score >= .75` 且任一侧规范名含空或重复时追加复核原因，不误伤规范名唯一及 `<.75` 候选。
- 回归：测重名不同 ORCID/机构、单侧重名、纯标点署名转 `'review'`，及无重名正常 `'auto'`。

### 第4次 · A

请求 SHA-256 `eae41f168a85af4a32efdfcb8edee0509972fac51a9c56f64447891cd0d11856`

### 一、归属纠正
不符合。
依据：L63–64 仅在 `new.institution_id` 非空时校验，漏检目标学者机构缺失但原学者与原始署名机构冲突的情形。
输入与结果：`new.institution_id=None, old.institution_id=1, author.institution_id=2`；实际放行保存，预期抛 409。
最小修复：改为 `if len({o for o in (new.institution_id, author.institution_id, old.institution_id) if o}) > 1:` 抛 409。
回归：测任一缺失且另两方冲突、三方一致、单方有值及全缺失。

### 二、候选分档
符合。
依据：L27–29 先判 `conflict` 一律返回 `'review'`；无冲突时按 `score >= 0.90` 返回 `'auto'`、`>= 0.75` 返回 `'review'`、其余返回 `'independent'`，与 `[0,1]` 有限分值规则一致。
输入与结果：`(0.95, True)→'review'`，`(0.90, False)→'auto'`，`(0.75, False)→'review'`，`(0.74, False)→'independent'`，实际与预期一致。
最小修复：无需修改。
回归：保持冲突优先及 0、0.75、0.90、1 边界测试。

### 三、展示申请
不符合。
依据：L110–113 对所有操作均附加 `r.c.evidence == payload.evidence`，使 ADD/REMOVE/CORRECT 换证据即可绕过唯一未办结限制。
输入与结果：同门户、同成果、`kind='ADD'`，依次以不同 `request_key` 和 `evidence='e1'/'e2'` 提交；实际第二单写入成功，预期抛 409。
最小修复：仅 `payload.kind == 'NEW'` 时附加 `r.c.evidence == payload.evidence`，其余类型不按证据过滤。
回归：测 ADD/REMOVE/CORRECT 换证据被拒、NEW 异线索放行、同键重发回显与改内容抛 409。

### 四、成果关联
不符合。
依据：`registry.py` L85–86 以 `norm(p.name)` 作键会覆盖同名作者属性；`matching.py` L34–35 去重并忽略空规范名，未拦截无法逐人区分的署名。
输入与结果：两成果题名、年份、期刊、摘要相同，左含两 `'Li Wei'`（ORCID `1`/`2`），右含一 `'Li Wei'`（ORCID `2`）；实际覆盖后 `score=1.0, reasons=[]` 判 `'auto'`，预期判 `'review'`。
最小修复：`facts` 保留规范名列表并按人存属性；`compare` 在 `score >= 0.75` 且任侧有重复或空规范名时追加 `reasons`。
回归：测同名异 ORCID/机构、空规范名及无重名正常关联。
