# AASP 协作入口

中文沟通，代码注释用中文。先辨明用户要审查、改动还是发布。只读审查直接给出依据和建议，跳过建分支、写日志和提 PR。

## 四天并行开发

二阶段先查[集成记录](docs/implementation.md#二阶段集成)。[第一阶段分工](docs/parallel.md)保留供追溯。1 号整合后端入口和快照，9 号整合前端入口，11 号维护公共回归。只改本人模块，其他入口提供接入说明。3、4、5 共用单来源批次，2、10 共用任务状态样例。模拟通过与真实联调分别记录。

## 修改前

1. 运行 `git status -sb` 和 `git log -3 --oneline`。核对任务号、范围、验收条件和现有改动。查相关 Issue 与 PR，遇到重叠先协调。无法访问时说明缺口，不推断任务无人认领。
2. 一个任务一个分支。已有对应分支就沿用。保护未提交改动，禁止直接推送 main。创建 Issue、推送、提 PR 和合并须有明确授权。
3. 按下表定位相关段落、实现、调用方和测试。只改任务范围内的文件。公共样式、路由、接口及迁移先协调。

## 按需读取

| 任务 | 先查哪里 |
|---|---|
| 分工、交接、提审 | [团队规范](团队协作规范.md)对应章节。Issue 记录实时分工，[阶段进度](docs/implementation.md)由协调人汇总 |
| 功能、缺陷 | [模块 SPEC](docs/specs.md)按 FR 编号或模块定位，核对现行行为与规划 |
| 接口、数据库 | [设计基线](docs/baseline.md)对应规则。按路径和方法查 [OpenAPI](docs/openapi.json)，只追踪相关 `$ref` |
| 环境、运行、测试 | [README](README.md)对应步骤和[检查表](团队协作规范.md#验证矩阵) |

## 实现边界

- Vue 3 + TypeScript 通过 `frontend/src/api.ts` 请求 `/api`。FastAPI 入口 `backend/app/main.py`。公开成果复用 `public_condition`，身份与认领复用 `auth.py`、`claims.py`。
- 采集由 `backend/app/collect.py` 写入 MySQL 8。四天内新增迁移按成员分段（如 104_01_import.sql），跨模块依赖先协调，保留历史脚本。测试用隔离库，凭据用环境变量，日志与截图脱敏。
- 质量检查和批量导入共用 `quality.decode_record` 解码 JSONL。批量导入和在线采集经 `collect.import_record` 共用 `quality.validate_metadata` 和 `quality.clean_record`。原始证据按原件计算摘要，规范值取清洗副本。变更清洗规则时同时验证[批次对账](docs/p05-quality.md)、在线任务和来源变更复核。
- 规划接口不能直接调用。契约冲突时列出路径、字段、双方依据与受影响调用方，暂停冲突部分。评审确认后同步前后端、SPEC、契约与测试。用 `backend/contract.py --write` 生成快照，禁止手改 JSON。

## 交付

三阶段 1 号维护[管理员审计汇总](docs/p01-integration.md#三阶段审计汇总)。在 backend 运行 `python -m app.audit_summary --help`。修改审计时间或统计口径时，在下列回归中加上 tests/test_audit_summary.py，核对分组与全部分页明细。

二阶段 1 号在 `create_app()` 注册 [审计查询](docs/p01-integration.md#二阶段管理员审计查询)。查询只读摘要，不返回 details、trace_id 或账号凭据。涉及该接口时在 backend 运行 `python -m pytest tests/test_audit_query.py tests/test_integration.py -q`，覆盖空库与升级库。

独立批量入口见 [云端采集与验收](docs/cloud-bulk.md)。改动单条导入涉及的字段、关联或校验时，同步检查 `scripts/openalex_publish.py` 和 `backend/tests/test_cloud_collect.py`。批量模式的证据定位为 OBS 对象 URI 加一基行号，保留旧版本地路径的读取能力。跨模块对账直接运行[当前版本联调用例](docs/p05-quality.md#与-4-号二阶段导入程序联调)，不导出旧分支。

三阶段 4 号的[多分片导入与对账](docs/p04-phase3-import.md)按全组剩余额度判断完成。仅此模式允许分片耗尽时提交尾批。修改检查点或存证核验时，在 backend 运行 `python -m pytest tests/test_cloud_collect.py tests/test_import_snapshots.py -q`，同时核对单片不足报错与多片续跑。

按改动范围执行检查，报告变更、结果、未验证项和遗留问题。首次复制[空白模板](开发日志/_模板.md)，以后在 `开发日志/<GitHub用户名>.md` 末尾按任务追加。用户名或任务号缺失时只交付待补草稿，不猜身份。合并前至少一名其他组员审阅通过。

架构、接口、关键约束或验证方式实质变化后，自动同步本文件并说明。多人涉及同一规则时，约定一人整合。

1 号维护 [后端接入与回退](docs/p01-integration.md)。采集和成果复核路由已在 create_app() 内注册，测试直接使用默认应用。执行器手动启动，见 [README](README.md#管理员采集任务)。临时路由用 create_app(router) 隔离验证，禁止重复注册。新增迁移按岗位号 101–111、两位序号 01–99 和用途命名，保留已应用文件。

## 成果发现与门户申请

先看 [验收范围](docs/specs.md#成果发现与门户申请)。discovery.py 按公开署名统计，portal_requests.py 管理门户展示和线索，portal_resolution.py 负责核实与归属纠错。更新后在各自开发库应用迁移 103_01、103_02，再启动后端。调整统计与检索时保留现有筛选参数，补跑 backend/tests/test_local_extension.py、backend/tests/test_portal_resolution.py 和 frontend/tests/local-extension.spec.ts。

## 发现页快照维护

发现页缓存失效见 [在线差量校正](docs/guest-performance.md#发现页在线差量校正)。先只读预检，修复操作单独核对版本和范围，不能直接调整版本。使用独立 MySQL 运行 tests/test_discovery_reconcile.py 和 tests/test_discovery_refresh.py。

## 分类与多类型元数据

先看 [第四阶段开发记录](docs/specs.md#第四阶段开发记录)。新增迁移 103_03、103_04。catalog.py 管理领域，registry.py 处理核准来源的元数据批次，matching.py 和 identity_review.py 分别负责成果和学者匹配。保留原采集和检索默认行为。变动后运行 test_catalog.py、test_reviews.py、local-extension.spec.ts 和契约校验。十万条基准仅在隔离库显式执行。

## P0 隔离验收

见[机构排名、审计与匹配](docs/p03-p0.md)。修改机构统计时核对公开条件、多机构去重及模拟过滤。无 DOI 弱匹配只在独立进程用 AASP_PAPER_MATCHING=1 验证，勿改变旧批次对账环境。audit_append_only.sql 限独立库显式测试，禁止接入共享迁移。普通回归运行 tests/test_p03_p0.py。检索人工标注与词项预检分开记录。

## 统计快照

统计分组与可选版本校验见 [统计快照隔离实验](docs/specs.md#统计快照隔离实验)。常规迁移不变。触发器脚本仅供隔离测试，勿接入启动、部署或采集流程。

学者列表条件及推荐规则见 [学者目录与同名消歧](docs/specs.md#学者目录与同名消歧)。变动后核对 test_scholar_directory.py、test_discovery_refresh.py、discovery-tools.spec.ts 与接口快照。

## 发布控制

变更 deploy 或 verify.yml 时核对工作流 Git blob、[审批和恢复步骤](deploy/README.md)，运行 python -B -m unittest discover -s deploy -v。保护暂停标记，合并、安装控制器、解冻和发布需要分别授权。

## 千问辅助功能

见 [千问辅助检索与解读](docs/specs.md#千问辅助检索与解读)。部署前按发布流程确认新增迁移 103_05，服务端环境变量使用 `DASHSCOPE_API_KEY`（北京），禁止写入前端或仓库。契约检查保留论文解读 200 的 text/event-stream 模型。测试使用隔离库运行 backend/tests/test_ai.py 和 frontend/tests/qwen.spec.ts，浏览器常规回归模拟模型响应，真实调用与回归分开。

学术助手前端入口 /assistant，后端 POST /api/me/ai/assistant。工具白名单见 backend/app/assistant.py，正文检索和引文核验见 backend/app/literature.py。沿用北京千问、登录保护、公开条件与逐次配额。回归补跑 backend/tests/test_assistant.py 和 frontend/tests/assistant.spec.ts，隔离测试禁止访问真实模型。

## 开放论文阅读

见 [开放论文阅读](docs/specs.md#开放论文阅读)。阅读接口每次检查 public_condition，禁止使用客户端传入的 URL 下载。二进制 PDF 纳入契约校验。回归运行 backend/tests/test_fulltext.py、frontend/tests/fulltext.spec.ts，生产构建保留同源 JS 格式的 PDF.js worker。

摘要入库由单条与批量路径共用 `collect.open_abstract`，旧投影重放及本地预览见 [云端批次说明](docs/cloud-bulk.md#论文摘要与本地历史演练)。变更时联跑 `backend/tests/test_p075.py` 和 `backend/tests/test_cloud_collect.py`。助手缺摘要时只按站内 DOI 读取许可匹配的开放材料，缓存命中也须重查公开条件。
