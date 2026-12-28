# 模块 SPEC 与验收追踪

本页将第一小组 SRS 的 FR-01～36 和 FR-25a 对照运行代码，作为后续迭代起点。现行契约由 [OpenAPI](openapi.json) 定义。下文“规划”为待实现约定，只有合入快照后才供正式调用。开发者在改动前更新对应段落，保留评审记录。

| 需求 | 主入口 | 已有验证 | 剩余工作 |
|---|---|---|---|
| FR-01～05 采集 | [任务接口](../backend/app/collection_tasks.py)、[执行器](../backend/app/collection_executor.py)、CLI | [任务回归](../backend/tests/test_collection_tasks.py)覆盖权限、重放与恢复 | 增量调度 |
| FR-06～15 清洗和消歧 | collect.import_record、save_authors | [复核测试](../backend/tests/test_reviews.py)覆盖 DOI 重复、来源变更、权限和审计回滚 | [分类导入与复核](../backend/tests/test_catalog.py)已覆盖四类元数据，待用独立标注集评估误合并率 |
| FR-16～18 领域 | collect.field_for_work、research_field | 公开链路含分类夹具 | [分类管理](../backend/app/catalog.py)已接入，历史统计按版本复现待验收 |
| FR-19～23 认领 | [claims.py](../backend/app/claims.py)、[claims.ts](../frontend/src/claims.ts) | [认领回归](../backend/tests/test_claims.py)、[浏览器流程](../frontend/tests/claims.spec.ts) | 持续验证并发、隐私和授权 |
| FR-24～26 含 25a 门户 | [auth.py](../backend/app/auth.py)、claims.edit_portal | [账号回归](../backend/tests/test_accounts.py)、认领回归 | 机构、领域标签与跨来源争议处理 |
| FR-27～30 检索 | [search.py](../backend/app/search.py)、[搜索页](../frontend/src/views/SearchView.vue) | [检索接口测试](../backend/tests/test_achievement_search.py)、[检索浏览器测试](../frontend/tests/achievement-search.spec.ts) | 分面、相关性评估 |
| FR-31～33 统计与创新 | [公开统计](../backend/app/statistics.py)、[论文合著图](p08-cooperation.md) | [统计快照](../backend/tests/test_statistics_v2.py)、[取样可见性](../backend/tests/test_cooperation.py)、[合著边权](../frontend/tests/cooperation.spec.ts) | 概览按公开论文取样，保留独立的固定撤权样例。[机构排名与学者网络](../backend/app/discovery.py)沿用各自的统计条件 |
| FR-34～36 审计监控 | auth.audit、claims.audit、audit_log、audit_query.py、audit_summary.py | [管理员审计查询](p01-integration.md#二阶段管理员审计查询)支持分页、时间、操作者和结果筛选，[只读命令](p01-integration.md#三阶段审计汇总)按时间窗口汇总操作与结果，认领回归覆盖审计失败回滚 | 持续监控与正式库授权证据待补。[隔离库日志保护](p03-p0.md)已验证 |

本阶段按[四天手册](parallel.md)交付。下文远期规划保留为课程需求追踪。

## 采集、清洗和治理

现行 CLI 对 OpenAlex、DBLP 小批论文采样。按来源和外部 ID 定位记录，同内容重放跳过，来源内容改变或新来源 DOI 命中已有成果时进入复核，保留已发布版本。不同来源的学者身份分开保存。原始记录、规则版本和问题码用于追溯。详见[数据源说明](data-sources.md)。

离线论文批次使用[清单与 JSONL](p04-batch-import.md)导入，四类计数为 `published`、`unchanged`、`review_required`、`failed`。对账按批次和原始行号定位，待复核行提供来源修订与 ETL 结果编号。模拟批次进入隔离测试库。

批量导入、在线采集及后台任务在 `collect.import_record` 共用[论文清洗规则](p05-quality.md)。保留原始证据，规范标题统一全半角、空白和 HTML 处理。非法日期、显式无效来源链接及敏感字段均阻止直接发布，入库计入 `review_required`。来源变更含此类问题时禁止批准。相同内容重放沿用历史处理结论。

成果复核（FR-10～15、34～36）已接入[默认应用](p06-reviews.md)。管理员从 `GET /api/admin/reviews` 查询队列，用 `GET /api/admin/reviews/{review_id}` 核对当前成果、提案和审批限制。提交 `POST /api/admin/reviews/{review_id}/actions` 时携带命令键、预期版本、决定和理由。批准 DOI 重复仅追加来源，批准来源修订须保留人工保护字段，驳回保留原公开版本。命令重放返回原回执，版本过期或同键不同内容返回 409。审计写入失败时事务整体回滚。

管理员使用 `GET /api/admin/collection-sources` 查询可用来源，使用 `GET /api/admin/collection-tasks` 按任务编号倒序查询后台任务。列表均返回 `{"items":[]}` 或带数据的 items 数组。详情和四个控制动作见[接口说明](p02-collection-tasks.md)。写请求校验浏览器来源和 CSRF。创建请求携带 source_id、request_key 和 parameters，成功返回 202 与任务详情。按[任务样例](examples/task.json)返回 task_id、status、processed、total、error_code 五个展示字段，并保留 run_id、source_id、version 和 progress。标识与版本为字符串，processed 为四类计数之和，未知总量返回 null，正常时 error_code 为 null。progress 分列 published、review_required、unchanged、failed 四个非负计数。动作携带 command_key、expected_version，非法迁移返回 409。普通用户访问返回 403。

- 待执行 PENDING → RUNNING → SUCCEEDED 或 FAILED。RUNNING 和 RETRYING 均可暂停为 PAUSED。暂停时取消定时重试，保留已用重试次数，恢复后从已提交的检查点继续。可恢复错误通过 RETRYING 重试，间隔 1、2、4、8 分钟，耗尽后 FAILED。停止后为 STOPPED。相同 run_id 重放不得新增重复成果。
- 统一成果类型 paper、patent、project、award。论文 DOI 去 URL 前缀并小写，专利号移除空格和分隔符，项目批准号生成标准键。获奖缺乏可靠编号时进入候选匹配。原值和清洗值分别保留。
- 弱标识匹配按原 SPEC 分段。低于 0.75 保持独立，达到 0.75 且低于 0.90 人工复核，达到 0.90 才允许自动合并。高相似标题与超过 80% 的作者冲突强制复核。学者 ORCID 冲突或姓名与机构同时冲突时禁止自动关联。
- 领域允许一个主领域、多个辅助领域。领域树变更需版本化，拒绝自环和祖先回挂。

验收时重复导入同一批次，比较规范成果数与来源记录数。再修改一条标题、撤销一项来源许可、模拟中途暂停，分别检查旧版保留、仅剩无许可来源的成果从各公开入口消失、恢复后无重复。匹配边界取 0.749、0.75、0.899、0.90。

## 身份、认领和门户

账号角色为 USER、SCHOLAR、ADMIN。注册不能指定角色。账号停用立即撤销会话。学者编辑门户同时校验角色和 portal_authorization，管理员按显式管理权限访问。公开门户用 scholar_id，受控编辑用 portal_id，申请用 claim_id。

现行示例假设公开学者 ID 为 42。登录后向 `POST /api/me/claims` 提交以下模拟材料，写请求头见[基线](baseline.md)。

```json
{
  "scholar_id": "42",
  "request_key": "example_request_001",
  "claimed_name": "示例学者",
  "claimed_institution": "示例大学",
  "contact": "scholar@example.org",
  "note": "示例材料用于核对机构与成果署名。",
  "links": [{"label": "机构主页", "url": "https://example.org/profile/42"}]
}
```

首次返回 201，例如 `{"id":"81","status":"PENDING_VERIFICATION","version":"1"}`。同申请人同键同内容重放返回 200 和当前申请摘要，同键改内容返回 409。证明链接 1～5 个，必须使用 HTTPS 且不含凭据。

| 原状态 | 操作 | 结果 |
|---|---|---|
| PENDING_VERIFICATION | verify / reject_verification | PENDING_REVIEW / REJECTED |
| PENDING_REVIEW | approve / reject | APPROVED / REJECTED |
| 任一待处理状态 | request_materials / 申请人补件 | 状态保留，supplement_requested 依次为 true / false |
| 任一待处理状态 | 申请人 withdraw | WITHDRAWN |

审核示例为 `POST /api/admin/claims/81/actions`，请求体 `{"command_key":"example_verify_001","expected_version":"1","action":"verify","reason":"已核对机构署名"}`。成功后取返回的新版本作下一命令的 expected_version。补件未完成时禁止验证通过和审核通过。终态禁止新命令，同键同内容重放返回原命令回执。

验收须覆盖同门户并发申请、审批与撤回竞争、停用申请人、管理员自审、审计失败回滚。审批通过时角色、授权、回执和审计同事务提交。申请人详情不能包含 review_history 和 applicant_login。门户编辑使用完整可编辑字段，未提供 homepage_url 会清空主页。

遗漏成果和归属纠错先记录申请，禁止前端直接改写 achievement_scholar。公共元数据、归属变化或低可信匹配须复核。验收检查申请人、管理员、无关学者三种身份和修改前后值。

## 检索、统计和公开口径

当前 `GET /api/statistics` 按全库公开成果计数。新增 `by_field` 按主领域返回字符串 ID `key`、名称 `label` 和数量 `count`，数量降序、同量按 ID 升序。未知年份仅从年度分布略去。每次重新核对公开成果及统计维度。默认沿用 UTC 当天的 v2 快照与逐行指纹校验。启用完整触发器且事务隔离级别为可重复读时，v3 使用变更版本。两种模式都只复用当日、无筛选、创建时间不晚于查询时刻的快照。版本依据或响应结构异常，类型、主领域合计与样本量不符，年度合计超过总数，或分组出现重复键、非正计数时重新聚合。未命中时先按成果类型、年份和主领域 ID 聚合，再查询领域名称和分类版本，写入 `statistics_snapshot`。起止日期表示快照观察日，未限制成果发表日期。并发请求可能留下相同快照。筛选联动和快照令牌仍属规划。

现行 `GET /api/achievements?q=graph&achievement_type=paper&year=2025&sort=newest&page=1&page_size=10` 按题名或作者姓名命中。可选 open_access 为 OPEN、CLOSED、UNKNOWN。排序 newest 或 oldest，年份空值置后，同年按 ID 升序。无命中返回 200 和空 items。`GET /api/statistics` 返回全库 total、by_type、by_year、by_field、definition、generated_at，年份为空的成果只参与总数和类型计数。

可选 `field_id` 按主领域筛选，例如 `field_id=42&field_id=81` 匹配任一所选领域，再与关键词、成果类型、年份和开放状态等条件取交集。领域 ID 是正整数，未匹配的合法 ID 返回空结果。列表和总量使用相同的公开范围。成果发现页支持单选，也保留 URL 中的多个领域条件。领域选项来自公开统计的 `by_field`，切换领域回到第 1 页。

规划约定如下。

- 保留原参数和默认顺序。新增 institution_id、source_id，重复参数表示同维并集，不同维度交集。领域和来源分面按主领域、主来源各计一次。已有多来源关联仍在详情展示。主来源选择及回填方案须先在迁移评审中确定。
- 新增 sort=relevance 时沿用第一小组 SPEC 的文本、时效、质量、来源权重 0.60 / 0.20 / 0.15 / 0.05。按未舍入分数排序，最终用 ID 消除并列。切换排序不改变命中集合。
- 检索返回新增 facets 和 snapshot_token。每个桶为 `{"key":"42","label":"示例领域","count":3}`。按规范成果 ID 去重后计算 total 与分面，再分页。统计接收相同筛选与快照，未传筛选保留全库概览。快照失效时返回 409，客户端重新查询，权限收紧立即生效。
- 机构排名按机构内不同成果计数，同机构多作者只计一次。基础合作关系按无序学者对及不同共同成果计数，排除自环。样本不足需提示，统计展示范围、样本量、口径与更新时间。创新项待团队选定，候选为可交互合作网络。

验收夹具使用两条公开成果、一条撤回成果。第一条有两个来源、两名同机构作者，第二条年份为空。预期 total 为 2，年度计数之和为 1，第一条对本机构和合作边各贡献 1。筛选到空集合时分面和结果同时归零。测试分页前后顺序、来源撤销和无授权数据泄漏。

## 工程验收

正式验收准备至少一万条学术成果，区分真实与模拟来源，演示采集、清洗、入库、检索、统计及至少一项创新。以常用检索 P95 ≤ 2 秒为架构目标，报告数据分布、并发和测试环境。管理员按时间、操作者、对象及结果查审计，普通用户无修改入口。监控任务失败率、索引延迟、审核积压及接口异常。

每项开发保留 SPEC 评审、对应提交、测试和人工修正证据。课程要求至少三个核心模块行覆盖率达到 80%，至少三个 AI 生成后人工修正案例，答辩演示至少两项 Agentic Coding 实践。五类代码智能体任务、提示词版本与效果、人工和 AI 审查差异、CodeArts 构建测试部署记录按实际发生收集。超过一小时的 AI 任务预设人工检查点。

## 成果发现与门户申请

- FR-27～30：成果检索可追加机构名称 institution、已许可来源名称 source。学者名独立查询只列公开门户及其公开成果。摘要高亮使用纯文本。
- FR-31～33：以一个公开学者为中心，按主领域和署名机构过滤公开成果，合作人数按公开门户去重。共同成果按成果 ID 去重，至少两项才展示合作边。仅展示最强的 20 条边并注明统计时间和样本量。
- FR-25、25a：已认领学者提交已有成果的补录或移除申请，管理员复核后只改变门户展示。未入库成果及公共元数据更正作为待核线索，不自动写入公共成果。输入说明和审核理由仅对申请人与管理员可见。
- 查询与展示口径：姓名搜索按当前核实的学者关联计数，固定每页 10 人。机构筛选表示成果中至少一位署名者有匹配机构，不推断学者当前任职。统计包含公开模拟成果时单列数量。摘要只高亮已有命中项中的关键词，不提供摘要全文检索。
- 演示入口：成果发现 → 按姓名查找学者 → 查看学者合作网络。学者在个人账户 → 查看门户授权 → 管理成果与查看申请提交。管理员在成果复核 → 审核学者成果申请处理。审批前复验授权、可见性和成果版本，拒绝重复审批。审核记录每页 20 条。
- 启动新版后端前，在 backend 目录对自己的开发库运行 `python -m app.cli migrate`，新增 103_01 门户申请表和 103_02 办理记录表。测试只使用独立数据库。尚需单独验收跨来源身份冲突处理与公共元数据变更、真实非论文数据、分类树管理、消歧复核联动、大规模性能与课程工程证据。

### FR-25a 受理后核实

1. 管理员进入成果复核 → 审核学者成果申请。默认展示待审核，选择“已受理待核实”查询 `GET /api/me/portal-requests?stage=ACCEPTED`，选择“线索办理记录”查询 FINISHED。申请人始终只能查询自己的记录。已受理但未办结的相同线索不能重复提交。对同一门户、同一成果和同一操作（ADD、REMOVE、CORRECT），待审核或已受理未办结时更换说明也返回 409。NEW 没有成果编号，按线索区分。相同请求键与相同内容重放返回原申请，复用键修改内容返回 409。
2. 补录先用既有采集流程导入来源并确认公开，管理员填入编号，预览成果和署名。未关联申请人的成果不能办结。核实只登记结果，不重复创建成果。
3. 归属纠错选择指定成果的原学者，限同名误关联至未认领、无 ORCID 的学者，且不得存在机构冲突、人工保护或重复关联。仅修正这一项的学者编号，保留原始姓名、顺序、来源标识和机构记录，不合并学者。其他情况需另行核实。
4. 管理员提交 `POST /api/admin/portal-requests/{key}/resolve`。核实通过传 confirm=true、reason、achievement_id、expected_version，纠错另传 previous_scholar_id。事务内复验申请人权限、公开条件与版本。成功返回 RESOLVED，纠错同步写版本快照、修改前后值、审计与索引更新事件。撤权、版本过期或重复办理返回 409。关闭传 confirm=false 和 reason，返回 CLOSED，保留原因，不更新成果。
5. 申请人可在门户申请记录看办理结果，已核实项可跳转公开详情。申请和受理记录保留，最终状态由办理记录计算。线索、审核意见和办理依据不写入公开成果。
6. 同一门户和成果已有编号更大的展示申请获批后，旧单不能再批准，仍可驳回。归属纠错核对原始署名、原学者和申请人三方的已知机构，出现不同机构编号则返回 409。办理时遇到版本冲突须重新预览。写入成功但刷新失败时，保留成功回执并提示刷新，不能继续操作旧列表。

## 第四阶段开发记录

### FR-16～18 分类管理

管理员从成果复核 → 领域管理与成果导入进入。按名称、编码、别名查找，留空按上级列出子节点。每次至多 100 项。支持非固定层数，根领域的 parent_id 为空。手工分类可改编码，来源分类保留外部编码。更新携带 version，锁定祖先链，拒绝自环、祖先回挂与过期写入。audit_log 保存修改前后内容、时间和操作者，界面列出最近 50 次修改。

主领域沿用 achievement.primary_field_id。修改辅助领域时读取成果当前版本，传完整编号列表，去重并排除主领域。空列表用于清除辅助关联。修改成功后记录审计、成果修订和索引更新事件。主领域筛选和统计默认口径不变。成果发现页通过“跨领域检索”独立入口查询辅助领域。搜索显式设置 include_secondary=true 后才计入辅助关联。详情按主领域在前返回 fields。

### FR-06～15 批量导入与消歧

分类导入走 [registry.py](../backend/app/registry.py)，使用 [四类导入说明](data-sources.md#按来源批量导入) 和 [样例](examples/catalog.json)。不接管原 OpenAlex、DBLP 采集执行器或大批量快照。原有 DOI 复核流程保持有效。

成果规则 catalog-match-v2 按类型隔离，先核对 DOI、专利号、项目批准号，再对同类型、相邻年份、题名前四字符相同的记录打分。最多取 101 条，出现多个疑似候选、超限或人工保护时禁止自动关联。来源冲突优先复核。题名与摘要用双字词频余弦，作者用 Jaccard。同年得 1、相差一年得 0.6。强编号一致得 1，弱标识按题名 45%、作者 25%、年份 10%、来源 10%、摘要 10% 求和。低于 0.75 独立入库，0.75 至不足 0.90 进原复核队列，达到 0.90 且未触发保护才追加来源。既有成果字段不被自动覆盖。作者冲突、多语言同编号、候选版本变化均有保护。候选得分达到 0.75 时，任一侧存在规范化后重名或空署名都转人工复核，包括稳定编号一致的情况。

分类登记导入在首次建档时保存格式和校验位正确、在该条成果中仅出现一次且尚未被占用的 ORCID。校验位遵循 [ORCID 标识符规则](https://support.orcid.org/hc/en-us/articles/360006897674-Structure-of-the-ORCID-Identifier)，仅用于排除录入错误。同条记录重复使用或校验位错误的编号只留在来源证据中。已有编号由原学者保留，低分或待复核的新档不重复占用。历史未绑定记录不自动回填。

学者规则按 ORCID 35%、机构编号 20%、姓名别名 15%、公开域名 10%、合作者 10%、领域 10% 计算。无可靠 ORCID 时其余特征合计不超过 0.65，保持独立。对库内已有 ORCID 精确匹配者最多取 500 行署名证据。低于 0.70 独立，0.70 至不足 0.88 转人工，达到 0.88 且无强冲突才关联。姓名与机构同时冲突或 ORCID 冲突禁止自动关联。人工通过时只改当前署名，包含版本、来源、原门户认领和人工保护检查，不移动其他成果或授权。暂不决定保留待办。已作决定可按状态查看。自动关联在同一事务写入 IDENTITY_AUTO，记录操作人、候选记录、成果及来源记录编号，不复制姓名或 ORCID。审计失败时回滚数据库变更。

分类、辅助领域、登记导入、署名决定、门户认领、门户编辑、展示申请及其审核和办结在写事务内复核并共享锁定账号与会话。会话失效或账号停用返回 401，当前角色与入口鉴权时不一致返回 403，不执行本次写入。门户授权与成果版本仍分别校验。

### 验收与局限

在仅供测试的 MySQL 环境，切换到 backend 后运行下列命令。coverage 是本机测试工具，不加入生产依赖。浏览器验证沿用仓库根目录 scripts/test-browser.py。隔离库用合成的 OpenAlex 题名修订和同 DOI 的 DBLP 记录，实测驳回修订、合并来源、刷新重读、公开详情和审计。该用例不拦截接口，不需要外部数据源。

```powershell
python -m coverage run --source=app -m pytest tests -q
python -m coverage report
python -m pytest -q -s tests/benchmark_catalog.py
python contract.py
```

十万条基准只测本地 TestClient 到 MySQL 的常用题名检索，不含外网、云存储、并发写入与真实分布。前缀召回可能漏掉改写与跨语言弱标识，回归样本不能推断泛化准确率。目前没有一键撤销已确认关联的操作，回退代码须保留迁移、原始证据和已有决定。分类历史记录不能替代历史统计快照。正式部署前协调 103_03、103_04 编号和新增索引构建窗口。

## P0 隔离验收

FR-10～15、31、36 的匹配条件、机构统计接口和审计测试见[专项核验](p03-p0.md)。GET /api/statistics/institutions 返回 items、sample_size 和 generated_at，按全时段公开且非模拟成果计算，最多展示 20 家有效机构。无 DOI 弱匹配为显式实验，默认保持旧批次口径。FR-27～29 的 20 条冻结查询已完成人工盲标，本地 Precision@10 为 0.980（196/200）。

## 统计快照隔离实验

常规启动不建新表，不装触发器。独立测试库可在停止读写时由有权限的账号一次性执行 [enable_statistics_cache.sql](../backend/enable_statistics_cache.sql)，再启动测试进程。不要在共享库或采集库执行。安装失败时停止，不手工补启用标记，也不调整服务器授权。

仅在可重复读事务中、存在启用标记且可见全部七个触发器时，使用独立 v3 快照。变更计数随写事务提交或回滚，按连接分槽，槽 1024 为安装标识。外键保证新增成果必须建立来源关联才能公开，删除关联会使快照失效。若更改外键、绕过触发器写入或恢复备份，弃用该实验库并从空白测试库重新验证。回退应用后继续读 v2，实验结束由测试夹具回收独立库。启用触发器会增加写入开销。

在 backend 执行 `python -m pytest -q tests/test_statistics_cache.py tests/test_statistics_v2.py` 检查两种模式。显式运行 `python -m pytest -s -q tests/benchmark_statistics.py`，同一批十万条模拟成果先测默认路径，再在独立测试库启用版本校验，对照除生成时间以外的完整响应。每组首次请求单列，后续 20 次按第 19 个耗时计算 P95。

## FR-27～30 检索计数与可选增量索引

公开条件、精确计数和字段约定沿用现有契约。筛选命中集支持越界页取总数。仅在独立实验库手动安装时启用检索投影，来源许可变化或修复积压时回退实时查询。见[安装边界、更新与复测](search-incremental.md)。

## 期末隔离验收

保留未指定 sort 的新到旧排序。显式 relevance 在同一公开命中集上按文本、时间、质量、来源 60/20/15/5 降序，再以年份降序和 ID 升序打破平局。文本采用题名完全匹配、前缀、包含、作者四档。新鲜度按十年线性衰减，缺失年份为零。数据质量以年份、摘要、主领域、标准键的完整度近似，来源按核准来源数计，两个封顶。逐页计算有界摘要片段，浏览器仅用文本节点展示。无关键词时沿用年份排序。验证撤权、空页、特殊字符和翻页总数。

管理员手工来源只用于登记公开元数据，须保留许可依据、字段映射和频控配置。禁止修改原采集来源，更新以版本防并发覆盖，停用阻止新导入，撤权隐藏没有其他许可的成果。监控仅供管理员查询聚合数据。隔离测试只使用人工核对的元数据，不访问外部采集器。

检索页首次从无关键词状态输入关键词、没有指定年份排序时选“最相关”，旧链接和 API 省略排序时仍按年份。相关性模式实时计算，沿用题名或作者字面命中，摘要用于结果展示。新鲜度使用数据库当前年份，跨年复验时核对名次变化。50 万脱敏副本的本地验证见[检索实验](search-incremental.md)，生产表现待测。

管理员读取历史统计使用 GET /api/admin/catalog/statistics-history，before 为上一批最后的快照编号。按存档 ID 递减最多取 10 条，排除有筛选条件的快照和不符合内部计数约束的记录。仅回放已存档的全库结果和分类版本，不能据此重建任意历史时点的原始数据。

成果来源撤销使用 POST /api/admin/catalog/works/{key}/undo-source，提交 version、review_id、reason。仅支持当前版本最后一次自动或人工重复来源关联。原始来源、修订和先前审核依据保留，回写复核项、成果版本、差异、索引事件及审计。已有后续编辑、版本错误、重复撤销或不对应的复核编号返回 409。普通账号不得访问。

[本地验收步骤和外部证据](final-acceptance.md)。开发环境不得替换正式库配置。以上为本地候选版的行为。
