# 3 号工程验收与答辩演示

截至 2026 年 12 月 26 日，三项修正已随 [PR #40](https://github.com/hint314/Academic-Achievement-Sharing-Platform/pull/40) 合入主线 `ee17ce6`。以下按[仓库工程验收约定](specs.md#工程验收)整理，课程认定以教师要求为准。

- **答辩展示**可从下方三分钟演示开始，再展示三项修正的提交差异。
- **独立练习**请先用[四道历史代码题](p03-review/exercise.md)作答，再看[提交的静态答卷](p03-review/submission.md)、[核验记录](p03-review/verification.md)和[提示词实验原文](p03-review/comparison.md)。

## 已合入的三项修正

3 号成员在对话中提供具体替换或代码，Codex 定位问题、提供提示、编写测试并代为应用及提交。查看[初始测试](https://github.com/hint314/Academic-Achievement-Sharing-Platform/commit/3f91372)和[开发日志](../开发日志/skdfndh.md)可核对责任分工。以下通过数为同一组六项测试逐次累计的结果。

| 提交 | 修正前的问题 | 修正与验证 | 通过数 |
|---|---|---|---|
| [caef60f](https://github.com/hint314/Academic-Achievement-Sharing-Platform/commit/caef60f) | 登记接口接受全角 DOI 前缀数字，规范键列只支持 ASCII | 限定半角数字，正常 DOI 链接仍能规范化 | 3/6 → 4/6 |
| [9d2a305](https://github.com/hint314/Academic-Achievement-Sharing-Platform/commit/9d2a305) | 规范化后的空姓名被计为共同合作者 | 过滤空白，异常样本从 0.90 降到 0.80，正常对照保持 0.90 | 4/6 → 5/6 |
| [17bcd54](https://github.com/hint314/Academic-Achievement-Sharing-Platform/commit/17bcd54) | V2 快照内部计数一致但和公开数量不符 | 核对字典中的样本量，错误快照重算，正确 V2 和 V3 均可复用 | 5/6 → 6/6 |

在 backend 目录运行 `python -m unittest discover -s tests -p test_p03_manual.py -v` 即可复演六项纯函数测试。PR #40 的相关后端回归为 48 项，已包含这 6 项。[主线检查](https://github.com/hint314/Academic-Achievement-Sharing-Platform/actions/runs/51945327464)覆盖契约与前端构建。

## PR #39 的验收基线

以下数据对应 [PR #39](https://github.com/hint314/Academic-Achievement-Sharing-Platform/pull/39) 的 `e2f0f7f`。PR #40 后没有重测全库覆盖率或完整浏览器套件。

| 证据 | 可说明的结论 | 不能据此推断 |
|---|---|---|
| [3 号开发日志](../开发日志/skdfndh.md)中 A5 覆盖率表 | 账号权限 243/254（95.67%）、门户认领 251/263（95.44%）、成果复核 234/254（92.13%），三个模块均超过 80% | 所有模块达标。采集为 79.73%，命令行入口为 0% |
| [后端与浏览器回归记录](../开发日志/skdfndh.md) | 合并前版本 6b29191 后端 246 项及 10 个子测试、Edge 58 项通过。整体行覆盖率 2958/3208（92.21%） | 覆盖率包含浏览器，或每个浏览器用例均调用真实接口 |
| [PR 检查](https://github.com/hint314/Academic-Achievement-Sharing-Platform/actions/runs/51928368895)和 [main 检查](https://github.com/hint314/Academic-Achievement-Sharing-Platform/actions/runs/51928428801) | 两次接口快照核对和前端构建通过。合并树与已测提交相同 | 自动执行了全套测试、CodeArts 流水线或云端部署 |
| 本轮专项复演 | e2f0f7f 在本机临时 MySQL 库 14 项通过，用时 24.93 秒，保留 Starlette 的 httpx 弃用警告 | 线上 50 万真实记录的并发性能 |

## 三分钟演示顺序

**0:00～0:30　交代输入和验证方式。** 展示上述提交和测试清单。先说明下载用模拟网络、登记与审批用隔离 MySQL。开始运行下方专项命令。用例名称可在详细输出中定位，具体数值看对应测试断言。

**0:30～1:15　实践一，定位断点恢复问题。** 打开[双分片断网测试](../backend/tests/test_fetch_snapshots.py#L61)。两个分片各收到 64 字节后模拟断网，第一轮报告 2 个失败、共 128 字节，不能把半片当成完整证据。恢复后两个请求分别从偏移 64 继续，逐片验证摘要和解压结果。第三次重复执行下载量为 0，且无网络请求。指向[实现变更](https://github.com/hint314/Academic-Achievement-Sharing-Platform/commit/62174feee124056c77b9100ffd0563ed510e425a)，说明如何用故障注入检验重试与恢复。

**1:15～2:05　实践二，从 AI 评审到反例验证。** 打开[撤权用例](../backend/tests/test_portal_resolution.py#L163)。Antigravity 提出入口鉴权可能过期，Codex 在入口验证后、业务写入前模拟注销、停用或降级。展示[写事务复查](../backend/app/claims.py)与测试断言。提交和审核返回 401，降级后编辑及办结返回 403。再核对原申请状态、门户版本及办结记录，证明失败操作没有改变业务结果。

**2:05～2:45　复核结果如何追溯。** 打开[浏览器实测用例](../frontend/tests/local-extension.spec.ts#L161)和[合成来源夹具](../backend/tests/browser_seed.py)。该用例通过 Edge 实际调用本地接口。先驳回题名变更，公开题名保留、来源为 OpenAlex。再批准同 DOI 来源，详情出现 OpenAlex 与 DBLP。刷新后核对理由和版本，按复核编号及动作查审计，每次操作恰有一条。现场要展示运行过程，请会前启动完整浏览器套件，专项 14 项不含 Edge。

**2:45～3:00　说明边界。** 合作网络以学者为中心，按不同共同成果计数，至少两项才展示连线。可打开[实现](../backend/app/discovery.py)和[学者页组件](../frontend/src/components/ScholarNetwork.vue)。概览页固定样例不能充当真实合作数据。真实数据规模、来源许可与性能由团队另附同一快照的证据。

## 复演命令

以下命令适用于已按 [README](../README.md) 配好 .venv 和独立本地 MySQL 的 Windows 副本。从仓库根目录运行，先核对本机测试配置，禁止使用线上连接。复演时无需重新采集。

```powershell
.\scripts\start-local.ps1 -NoWeb
Set-Location backend
..\.venv\Scripts\python.exe -m pytest -v --tb=short `
  tests/test_fetch_snapshots.py::test_disconnect_both_then_handoff `
  tests/test_catalog.py::test_import_orcid_chain `
  tests/test_catalog.py::test_unreliable_orcid_kept_only_as_evidence `
  tests/test_portal_resolution.py::test_revoked_during_request `
  tests/test_portal_resolution.py::test_concurrent_proposals `
  tests/test_statistics_cache.py::test_invalid_snapshot_is_rebuilt
Set-Location ..
```

需要完整浏览器回归时，在同一副本继续运行以下两行。此入口使用 Edge 和临时库，自动清理测试库。演示完成后只关闭本次启动的独立服务。

```powershell
$env:VITE_COLLECTION_TASKS = 'true'
.\.venv\Scripts\python.exe scripts/test-browser.py
```

本轮 14 项复演使用既有共享解释器及隔离库环境变量，pytest 使用 `-q`。上方 `-v` 便于现场展示。覆盖率复测按[模块 SPEC](specs.md#验收与局限)执行。

现场可能被问到为什么统计测试占 6 项。打开[快照异常回归](../backend/tests/test_statistics_cache.py#L78)，依次说明误用筛选快照、总量错误、领域计数错误、版本依据损坏、年度计数异常及缺字段。六种情况均应重新聚合。其余 8 项包括双片续传 1 项、ORCID 2 项、门户撤权 4 项、并发防重 1 项。

## 五类任务记录与提示词对照

按本次实际工作归类，待对照课程正式分类。下表为任务摘要，不作为逐字提示词存档。

| 工作 | 交给智能体的任务 | 人可核验的输出 |
|---|---|---|
| 需求核对 | 比较 SPEC 的权重、阈值与实现 | [成果匹配](../backend/app/matching.py)按题名、作者、年份、来源、摘要分别取 45%、25%、10%、10%、10% |
| 代码评审 | 让 Antigravity 在 PR #38 后找遗漏和分工风险 | 找到 ORCID 首次绑定缺口，原测试手工预置了学者 |
| 代码实现 | 在独立分支完成 A1～A5，保留冲突保护 | [登记入口](../backend/app/registry.py)和[候选判定](../backend/app/identity_review.py) |
| 测试与调试 | 先复现，再做完整回归 | [并发测试](../backend/tests/test_portal_resolution.py#L208)验证同键重放、不同说明防重和不同 NEW 线索 |
| 性能分析 | 分开比较统计指纹和隔离库版本校验 | [PR #35](https://github.com/hint314/Academic-Achievement-Sharing-Platform/pull/35)及开发日志中的十万条实验，未在线上启用实验脚本 |

## 提示词与人工审查对照

实验使用同一模型、同一历史版本和四道题，按 A、B、B、A 顺序各做两次。两版均有效判断 8/8，各有两次合规项判断且均无误报。B 对合法回归路径的说明更明确，平均 63.19 秒，A 平均 50.82 秒。题目重复、样本很小，不能推断通用优势。完整提示、输入摘要、逐题评分和四份输出见[对照报告](p03-review/comparison.md)。

静态答卷四题主判断均正确。Codex 按项目行为核验后给出 14/16，差异集中于相同 NEW 线索防重、空规范姓名两处。答卷人未运行测试，后续片段验证由 Codex 执行。历史练习与 PR #40 的三次实际修正分别记录，不能重复计数。

## 团队最后补证

| 待补项 | 建议对接 | 最低可核对材料 |
|---|---|---|
| 人工参与认定 | 3 号及课程负责人 | 核对上述人机分工是否符合课程口径。独立答卷未确认盲审条件，若要求正式组员评审，另附真实评语 |
| CodeArts | 流水线维护成员 | 仓库与提交号、构建和测试任务链接、部署环境与时间、发布版本和健康检查。截图遮挡凭据及个人资料 |
| 真实数据和检索 | 7 号、11 号 | 独立快照标识、真实及模拟数量、来源许可、查询集、并发和 P95，注明网络与缓存状态 |
| 设计一致性 | 模型与实现负责人 | 以 FR-25a 为例，对照申请人、管理员、受理、核实、回执和审计，将模型原件页码与 [SPEC](specs.md#fr-25a-受理后核实)、[接口](openapi.json)、[实现](../backend/app/portal_requests.py)和回归结果串联 |
