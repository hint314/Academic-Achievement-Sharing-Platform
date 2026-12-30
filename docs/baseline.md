# AASP 团队设计基线

业务起点为 `0c76b8d`，协作基线已合入 `9986e57`，四天开发按[分工手册](parallel.md)锁定共同提交，API 版本 `0.1.0`。这份基线记录当前开发约定及与第 5 次合并稿的差异。后续以所在分支最近合入的决策为准。

## 从哪里开始

| 要解决的问题 | 共同依据 | 冲突时怎么做 |
|---|---|---|
| 老师验收什么 | 课程任务书第四章，需求编号沿用第一小组 SRS/SPEC V1.1 和需求分析 V1.3 | 发现遗漏就登记到[模块 SPEC](specs.md)，保留验收目标 |
| 当前接口怎么调 | [OpenAPI 快照](openapi.json)，运行服务的 `/docs` 与 `/openapi.json` | 快照和服务不一致时先检查分支与依赖，再运行契约校验 |
| 字段实际存在哪里 | [版本化迁移](../backend/migrations/)按文件名顺序应用 | 保留已应用的历史文件，变更通过新增迁移落地 |
| 接下来做什么 | [模块 SPEC](specs.md)的规划段和下表 | 先确定输入、权限、状态、异常与验收，再并行写前后端 |
| 为什么与旧稿不同 | 本页决策表、第 5 次合并稿、[历史实现记录](implementation.md) | 新决策在同一变更中写清原因、影响、兼容办法和验证结果 |

技术边界为 Vue 3 + TypeScript → FastAPI → MySQL 8。浏览器复用 `frontend/src/api.ts`，业务授权由后端判断。CLI 和后台采集任务共用导入逻辑。执行器由独立进程手动启动。CSS、缓存和华为云流水线均属规划能力。

## 第 5 次合并稿与当前实现的对应关系

下表省略统一前缀 `/api`。左列是原设计语义，供追踪使用。现行 URL、大小写、参数和响应以快照为准。规划路由仅预留名称，前端联调前要检查是否已进入快照。

| 合并稿路径或功能 | 开发采用的路径 | 裁决与缺口 |
|---|---|---|
| GET /achievements 与 /achievements/{achievementId} | GET /achievements 与 /achievements/{achievement_id} | 沿用现有列表和详情，分面与快照待加 |
| GET /scholar-portals/{portalId} 及其 /achievements | GET /scholars/{scholar_id} | 公开门户内嵌 items。学者 ID 和门户 ID 不能互换 |
| POST /claim-applications 及 /{applicationId}/submissions | POST /me/claims | 一次提交即待验证，无独立草稿或二次提交 |
| GET /claim-applications/{applicationId} | GET /me/claims/{claim_id} | 申请人视图，另有 GET /me/claims |
| POST /claim-applications/{applicationId}/supplements、/withdrawals | POST /me/claims/{claim_id}/materials、/withdraw | 追加版本或撤回，共用版本与重放规则 |
| GET /admin/claim-applications、POST /admin/claim-applications/{applicationId}/decisions | GET /admin/claims、POST /admin/claims/{claim_id}/actions | 队列按 q、status 筛选，管理员摘要含 applicant_login 和 claimed_institution。详情另用 GET /admin/claims/{claim_id} |
| 管理员账号目录 | GET /admin/accounts | 按 q、active 筛选人工账号，过滤后计数及分页 |
| GET /statistics/achievements | GET /statistics | 现行仅全库概览，筛选统计见 SPEC |
| GET /admin/collection-sources、GET/POST /admin/collection-tasks、GET /admin/collection-tasks/{taskId} | 已接入，参数为 {task_id} | 管理员读来源、列表和进度，创建返回 202 |
| POST /admin/collection-tasks/{taskId}/stops、/retries、/resumptions | 已接入，参数为 {task_id} | 另支持 /pauses，四个动作均校验版本与命令键 |
| 复核对象选择 | GET /achievements、GET /admin/catalog/fields、GET /admin/catalog/works/{key} | 题名及领域关键词沿用现有查询，成果领域读取增加可空 latest_review_id。候选仅供核对，撤销沿用原权限、版本及来源检查。 |
| 成果去重与来源复核 | GET /admin/reviews、GET /admin/reviews/{review_id}、POST /admin/reviews/{review_id}/actions | [管理员复核](p06-reviews.md)，写入校验 CSRF、命令键和版本 |
| 审计日志 | GET /admin/audit-logs | [管理员只读查询](p01-integration.md#二阶段管理员审计查询)，按时间、操作者 ID 和结果筛选，仅返回摘要 |
| GET /admin/statistics/portal-claims、/claim-reviews、/data-quality | 规划沿用三条管理员统计路径 | 受控数据仅输出聚合，暂未开放 |

现行补充接口包括健康检查、注册登录、会话、本人门户列表、受控预览与编辑、管理员账号。详见[账号](authentication.md)和[认领](claims.md)。页面路由与 API 路由分开维护。

学术助手通过 [独立页面](../frontend/src/views/AssistantView.vue) 调用 POST /api/me/ai/assistant，仅限登录用户。详见[助手契约](specs.md#知源学术助手)。不新增迁移，沿用 103_05 的用量表，统计工具复用既有公开统计快照。工具不能变更业务记录。多篇对比和开放正文问答通过 mode、ids 显式选择，复用助手接口。正文来源和核验见 backend/app/literature.py。

## 数据与业务约束

| 合并稿概念 | 当前物理对象 | 使用约定 |
|---|---|---|
| academic_domain、achievement_domain | research_field、achievement_field | 主领域取 achievement.primary_field_id，多领域关系供扩展 |
| source_registry、collection_task | data_source、ingestion_task | 数据源、任务、原始记录、修订分开，迁移 102_01 增加 collection_job 和 collection_command，支持检查点恢复 |
| portal、portal_grant | scholar_portal、portal_authorization | 角色与具体资源授权分别检查 |
| publication_release、publication_item、publication_pointer、publication_block | 当前由 main.public_condition 实时判断 | 当前无等价快照，禁止向前端承诺跨请求固定版本 |
| work_item、api_idempotency | etl_record_result、review_command、claim_application、claim_command 等分担 | 待复核与认领命令分别处理，不能假设已有通用队列 |

数据库沿用第一小组 A-1.2 和 002～004 增量迁移。合并稿 schema.sql 仅供设计对照，禁止与迁移链混用。四天期间使用 101～111 成员号段并附两位个人序号（如 104_01），在任务中登记改表范围与迁移编号，合并前检查重号、旧数据兼容和迁移重放。已应用脚本有校验和。

公开成果须同时满足 PUBLISHED、merged_into_id 为空、至少一个关联来源的 license_status 为 APPROVED。列表、详情、门户成果、统计共用 `public_condition`。门户隐藏后公开门户返回 404，公开成果本身仍按成果规则判断。模拟记录保留 `synthetic` 标志。受控证据、联系方式和内部审核意见不能进入公开响应、测试截图样例或日志。

## 接口共同约定

- 路径使用小写复数资源和短横线，JSON、查询参数使用 snake_case。前端请求函数已添加 /api。URL 中的数字 ID 按路径整数解析，JSON 中的实体 ID 和乐观锁版本使用十进制字符串，材料序号 `materials[].version` 是整数。前端不要转 Number。
- 时间使用带时区的 ISO 8601，服务返回 UTC。空值与字段缺席分别按 OpenAPI 的 null 和 required 处理。检索年份为 1900 年至服务端当前年份的下一年（含），请求时校验。分页从 1 起，默认 20，上限 100，列表返回 items、total、page、page_size。当前门户内嵌列表和授权列表不分页。
- `x-access` 标明调用身份。登录会话由浏览器管理 HttpOnly Cookie `aasp_session`。写操作带 `X-AASP-Client: web`，登录后的写操作另带当前会话的 `X-CSRF-Token`。沿用同源请求和来源校验。受控响应禁止缓存。
- 错误体使用 `{"detail":"说明"}`，字段校验可另含 `errors: [{field, message}]`。按状态处理，禁止依赖中文文案判断业务。401 重新登录，403 检查权限或请求来源，404 资源不可见，409 刷新对象并核对原操作，422 修正输入，429 遵循 Retry-After。
- 同一意图因网络失败重试时复用原键与原内容。认领提交用 request_key，补件、撤回、审核用 command_key 和 expected_version。门户 PATCH 仅用 expected_version。版本冲突不得自动覆盖。具体例子见[模块 SPEC](specs.md)。

## 一次协作变更

按[团队协作规范](../团队协作规范.md)在 GitHub Issue 认领任务并检查已有 PR。Issue 记录实时分工，个人贡献按[填写示例](../开发日志模板.md)追加，[阶段进度](implementation.md)由协调人汇总。

1. 从同一提交建分支，任务中填 `需求编号 / 负责模块 / 接口与表 / 调用方 / 验收例子`。多人改同一资源先指定一位整合人。
2. 在 SPEC 写出正常、空结果、越权、冲突或重试样例。前端和后端先核对路径、字段类型、可空性及权限。未确定项标为待定，禁止各自引入同义字段。
3. 接口实现与文档同批提交。修改 FastAPI 参数、请求模型、[响应模型](../backend/app/contracts.py)或路由的 contract 声明，更新前端类型与调用方。保留旧调用方式，破坏性变更须记录迁移窗口、调用方切换和回退方法。
4. 从仓库根目录运行 `.venv/Scripts/python.exe backend/contract.py`。有意修改契约时先核对差异，评审确认后再执行 `.venv/Scripts/python.exe backend/contract.py --write`，用 `git diff -- docs/openapi.json` 复核，重新运行检查。合并分支时以合并后的声明重新生成快照。
5. 按[验证矩阵](../团队协作规范.md#验证矩阵)选择回归范围。提交说明附需求编号、实际命令、结果、待验证项及人工复核结论。契约检查只比较声明与快照，真实响应、权限与事务由业务测试验证。

AI 从 [AGENTS.md](../AGENTS.md) 按任务定位资料。分派工作可复制[任务卡](../团队协作规范.md#给-ai-的任务卡)。
