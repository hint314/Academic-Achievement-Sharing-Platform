# Academic Achievement Sharing Platform

## 团队与 AI 开发入口

**[四天并行开发手册](docs/parallel.md)** · 先按 1～11 号查交付范围和联调对象。3、4、5 号取[批次清单](docs/examples/manifest.json)和[模拟记录](docs/examples/records.jsonl)，2、10 号取[任务响应](docs/examples/task.json)。

- 组员从[团队协作规范](团队协作规范.md)进入，查看 [Issues](https://github.com/hint314/Academic-Achievement-Sharing-Platform/issues)、[待审 PR](https://github.com/hint314/Academic-Achievement-Sharing-Platform/pulls)与[阶段进度](docs/implementation.md)。首次记录请复制[空白日志](开发日志/_模板.md)，参考[填写示例](开发日志模板.md)。
- AI 从 [AGENTS.md](AGENTS.md) 进入。按任务查[设计基线](docs/baseline.md)、[模块 SPEC](docs/specs.md)和[现行接口](docs/openapi.json)中相关部分。

安装后端依赖后，在仓库根目录执行以下检查，无需启动 MySQL。

```powershell
.venv/Scripts/python.exe backend/contract.py
```

契约变更需要同步请求、响应、权限、调用方和测试。评审后执行 `.venv/Scripts/python.exe backend/contract.py --write`，检查 `git diff -- docs/openapi.json` 并再次校验。请勿手工维护生成的 JSON。

AASP 学术成果分享平台。当前工程版本0.1.0，采用Python FastAPI、Vue 3/TypeScript和MySQL 8，沿用第一小组需求及A-1.2数据设计。

## 当前可运行内容

少量公开论文导入、来源与处理结果留存、成果检索/类型与年份过滤/稳定分页、详情、学者门户和基础数据概览。支持注册、登录退出、个人中心、三类角色、门户资源权限、管理员账号启停，以及认领、补件、撤回、管理员验证/审核与获授权后的门户编辑。完整异步治理、CSS和云部署按docs/implementation.md继续实现。

## 本机启动

从 PR #31 或更早版本升级时，先为当前分支使用独立开发库。新增 103_02～04 涉及门户办理、领域版本与候选索引、署名复核。启动脚本会应用迁移。手动启动时在 backend 目录运行 `python -m app.cli migrate`。旧分支使用自己的旧库，混用升级后的库会触发迁移历史缺失检查。不要删除历史迁移或清空数据库。

需要Python 3.11、Node 24及MySQL 8.0.16+。Windows脚本使用本机MySQL Server 8.0安装目录，运行数据位于LocalAppData/AASP/mysql，原始元数据及日志位于runtime。MySQL监听127.0.0.1:33077，应用使用独立数据库账户，随机密码保存在被Git忽略的.env。

首次安装依赖，在仓库根目录执行。

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci
```

启动本地数据库及前后端。

```powershell
.\scripts\start-local.cmd
```

前端地址为http://127.0.0.1:5173，API文档为http://127.0.0.1:8000/docs。CMD入口为该次PowerShell子进程设置执行策略，适用于直接运行PS1被执行策略拦截的环境。使用既有MySQL时按.env.example配置DATABASE_URL，再从backend目录执行数据库迁移和uvicorn。

## 账号与管理员

普通用户可以从网页右上角注册。用户名为3–40个字符，字母开头，可含数字、点、下划线和连字符，不区分大小写；密码为12–128个字符。注册时不能选择或提升角色。

本地服务启动后，在仓库根目录初始化首个管理员。按提示输入两次密码，输入过程不回显；没有默认管理员密码。

```powershell
.\scripts\create-admin.cmd --login-name admin
```

此命令仅用于首次初始化，不会重复创建管理员，也不会将已有普通账号提升为管理员。采集器的system-import是无登录凭据的停用内部主体，不会影响首个管理员初始化。管理员登录后可进入“账号管理”，启用或停用普通用户及学者账号；停用立即撤销该账号的所有登录会话，重新启用后须重新登录。

学者角色与具体门户授权分别校验。管理员审核认领通过时，在同一事务内建立门户授权、将普通用户升级为学者并记录审计；用户不能自行选择角色。认证接口及本地/部署配置见[账号与权限说明](docs/authentication.md)。更新正在运行的工程后，先执行stop-local.cmd再执行start-local.cmd，使后端加载新接口并应用新增迁移。

## 门户认领与维护

1. 普通用户登录，从成果作者进入学者门户，点击“认领此门户”。填写姓名、机构、联系邮箱、认领说明和1–5个HTTPS证明链接。
2. 在“我的账号”进入“我的认领申请”，查看状态；未结束的申请可以补充材料或确认撤回。
3. 管理员在导航“认领审核”中查看申请，可要求补件、验证通过/不通过，再审核通过或驳回。处理意见须填写；内部备注仅管理员可见。管理员不能审核自己的申请。
4. 申请通过后，申请人从申请详情或“我的账号”进入获授权门户，编辑简介、研究兴趣、个人主页和公开状态。再次登录不是授权生效的前提。

五种认领状态沿用既有设计。补件保留材料历史，不引入额外状态；补件要求未满足时不能验证或审核通过。提交、撤回与审核支持重复请求识别及版本冲突检查，同门户最多一份待处理申请，已认领门户不能再次申请。联系方式与证明材料仅申请人、管理员可见，不进入公开门户或审计详情。当前证明材料支持文字说明与HTTPS链接，不提供附件上传，也不自动抓取证明链接。详细接口与事务规则见[认领与门户维护说明](docs/claims.md)。

## 管理员审计查询

登录管理员账号后调用 `GET /api/admin/audit-logs`，可按时间、操作者 ID 和操作结果分页筛选。[请求示例和迁移验证](docs/p01-integration.md#二阶段管理员审计查询)列出了返回字段和复验步骤。

## 云端批量采集

使用 [OpenAlex 快照采集与容量验收](docs/cloud-bulk.md) 在独立进程中分批筛选论文、上传私有 OBS 并写入 MySQL。适用于批量新增，沿用质量校验和公开判断。此入口与管理员的小批在线任务独立，默认不会自动运行。

## 管理员采集任务

启动前在 PowerShell 设置 `$env:VITE_COLLECTION_TASKS='true'`，然后按上文启动项目。已运行的前端需重启才能加载开关。管理员登录后进入“采集任务”。默认后端已提供来源、任务列表、创建、详情及四个控制操作。空库需先[登记获准的来源](docs/p02-collection-tasks.md#接入与运行)。

执行器独立运行。在仓库根目录另开终端，使用同一数据库配置执行以下命令。

```powershell
Set-Location backend
../.venv/Scripts/python.exe -m app.collection_executor
```

按 Ctrl+C 结束执行器，再关闭本地服务。执行器离线时新任务保持待执行，重启后可领取就绪任务。

## 管理员人工复核

启动后在 `/docs` 查看 [复核接口](docs/p06-reviews.md)。管理员可用 `GET /api/admin/reviews` 分页查询候选重复和来源变更，读取详情后按版本批准或驳回。写入需要同源会话、客户端标识和 CSRF 令牌。项目迁移器会应用 `106_01_review_commands.sql`。复核使用同步请求，无需启动采集执行器。

从仓库根目录检查正式契约和隔离数据库中的审批流程。

```powershell
.venv/Scripts/python.exe -X utf8 backend/contract.py
Push-Location backend
../.venv/Scripts/python.exe -X utf8 -m pytest tests/test_reviews.py tests/test_integration.py -q
Pop-Location
```

## 导入首条真实样本

从backend目录执行。命令使用OpenAlex单作品公开API，来源和许可记录见docs/data-sources.md。采集器支持AASP_HTTP_PROXY，Windows下也读取当前系统代理。

```powershell
../.venv/Scripts/python.exe -m app.cli collect-openalex --work-id W2741809807 --limit 1
```

默认搜索采样命令为collect-openalex --query "software engineering" --limit 10，另一来源为collect-dblp。遇到限流或人机验证时明确报错，按来源要求处理。大量采集前需确认许可、配额并配置密钥。

已有批次文件时，使用独立的 `app.batch_import` 命令离线导入并输出逐行对账。清单、样例和操作步骤见[批量导入与对账](docs/p04-batch-import.md)。

## 验证

成果复核已接入管理员菜单和 `/admin/reviews`。采集任务页面需开启 `VITE_COLLECTION_TASKS=true`。常规后端测试包含快照与批量采集模拟用例，500 条真实样本另按[质量与批量导入联调](docs/p05-quality.md#与-4-号二阶段导入程序联调)复验。参阅[二阶段集成记录](docs/implementation.md#二阶段集成)及[第一阶段验收记录](docs/p11-acceptance.md)。

[GitHub Actions](.github/workflows/verify.yml) 在目标为 main 的 PR 和 main 推送时检查接口快照与前端构建。MySQL 业务回归和 Edge 联调仍由模块负责人及 11 号在隔离环境执行。

后端测试会新建随机命名的aasp_test_数据库，测试后删除该测试库，使用本地工程生成的管理凭据。

```powershell
cd backend
../.venv/Scripts/python.exe -m pytest tests -q
cd ../frontend
npm.cmd run build
cd ..
.venv/Scripts/python.exe scripts/test-browser.py
```

完整浏览器测试需要本机Edge及已启动的本地MySQL。test-browser.py会创建临时测试库、生成三类角色及模拟成果，在独立端口启动前后端；结束后停止测试进程并删除测试库，不改变开发库中的账号和成果。截图保存在runtime/browser-qa。直接在frontend执行npm.cmd run test:e2e仍可检查正在运行的公开链路；未提供隔离测试夹具时会跳过账号与认领测试。

停止本地开发服务使用scripts/stop-local.cmd，数据库与原始数据保留。

当前测试覆盖公开链路、来源许可收紧、重复与变化数据、隔离复核、参数、迁移重放、密码散列、登录会话、角色/资源越权、CSRF、限流、账号停用、认领完整流程、审批与撤回竞争、幂等重放、材料隐私及事务回滚。完整验收规模、P95目标和所有业务功能尚待对应阶段验证。
