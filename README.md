![知源 · AASP 学术成果分享平台](docs/aasp-banner.svg)

<p align="center">
  <a href="#本机启动"><strong>本机启动</strong></a> · <a href="#功能演示">功能演示</a> · <a href="#开发导航">开发</a> · <a href="#验证">验收</a> · <a href="#常见问题">排障</a>
</p>

**知源 · 学术成果分享平台（AASP）** 汇集公开学术成果。访客可以从一篇论文找到作者、合作关系和署名机构，学者可以认领门户、补录成果，管理员负责核实来源、审核归属和追踪变更。

- **体验**　[启动本地服务](#本机启动) → [导入一篇论文](#导入首条真实样本) → [浏览成果与学者](#功能演示)
- **开发**　[团队协作规范](团队协作规范.md) · [AI 开发约定](AGENTS.md) · [接口契约](docs/openapi.json) · [前端指南](frontend/README.md)
- **验收**　[检索盲标与机构排名](docs/p03-p0.md) · [人工修正与提示词对照](docs/p03-acceptance.md) · [持续集成](https://github.com/hint314/Academic-Achievement-Sharing-Platform/actions/workflows/verify.yml)

<details>
<summary><strong>界面预览</strong>　成果详情与移动端学者门户</summary>

<p align="center">
  <img src="开发日志/p09-v2/p09-detail-1366.png" width="74%" alt="桌面端成果详情，展示作者、来源与摘要">
  <img src="开发日志/p09-v2/p09-scholar-390.png" width="22.5%" alt="手机端学者门户，展示学者信息和成果列表">
</p>

[成果检索](开发日志/p11/search-1366.png) · [成果详情](开发日志/p09-v2/p09-detail-1366.png) · [学者门户](开发日志/p09-v2/p09-scholar-390.png) · [采集管理](开发日志/p10-v2/collection-desktop.png) · [成果复核](开发日志/p09-v2/p09-reviews.png)

截图来自阶段联调记录，实际界面以当前分支为准。

</details>

## 本机启动

使用 **Windows PowerShell**，在仓库根目录运行命令。准备 Python 3.11、Node.js 24 和 MySQL Server 8.0（最低 8.0.16）。浏览器联调另需 Microsoft Edge。

### 安装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci
```

### 启动服务

首次启动会初始化本地数据库、生成 `.env` 并执行迁移。已有其他副本或需要升级旧库时，先看[多副本与版本升级](#多副本与版本升级)。

```powershell
.\scripts\start-local.cmd
```

- **知源网页** · [打开成果发现](http://127.0.0.1:5173/)<br>
  空库也能看到检索框。
- **FastAPI** · [交互文档](http://127.0.0.1:8000/docs) · [健康检查](http://127.0.0.1:8000/api/health)<br>
  正常时返回 `"status": "ok"`。
- **MySQL** · `127.0.0.1:33077`<br>
  默认开发库为 `aasp_local`。

### 导入首条真实样本

新库没有预装论文。以下命令会访问 OpenAlex 并写入当前开发库。先确认 `.env` 指向本地库，再按[数据来源与许可](docs/data-sources.md)配置访问条件。已有数据时可直接进入[功能演示](#功能演示)。

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m app.cli collect-openalex --work-id W2741809807 --limit 1
Pop-Location
```

查看回执。首次发布后回到首页，清空筛选并刷新。重复导入同一版本会显示 `unchanged`，需要人工复核的记录暂不作为新成果公开。

<details>
<summary><strong>其他数据入口</strong>　关键词采样、离线批次与云端快照</summary>

- **关键词采样**　在 `backend` 目录使用 `..\.venv\Scripts\python.exe -m app.cli collect-openalex --query "software engineering" --limit 10`。DBLP 对应子命令为 `collect-dblp`。遇到限流或人机验证时暂停，检查来源要求与配额。
- **离线数据**　按[批量导入与对账](docs/p04-batch-import.md)处理已有文件。[模拟清单](docs/examples/manifest.json)和[三行样例](docs/examples/records.jsonl)只用于隔离测试库。
- **云端批量采集**　[快照与容量验收](docs/cloud-bulk.md)涉及私有 OBS 和 MySQL，需单独启动。日常本地演示无需连接云端。

</details>

### 停止服务

若另外启动了采集执行器，先在它的终端按 `Ctrl+C`。回到启动服务的 PowerShell 窗口，执行以下命令。开发库和原始数据会保留。

```powershell
.\scripts\stop-local.cmd
```

## 功能演示

| 角色 | 建议操作 | 可以核对的结果 |
| :--- | :--- | :--- |
| 访客 | [成果发现](http://127.0.0.1:5173/) → 组合筛选 → 成果详情 → 点击作者 | 来源、更新时间、公开成果和学者合作网络 |
| 访客 | [数据概览](http://127.0.0.1:5173/overview) → 查看排名 | 类型、年度、主领域分布和机构排名 |
| 注册用户 | 学者门户 → 认领此门户 → [我的认领申请](http://127.0.0.1:5173/claims) | 申请进度、补件和撤回 |
| 获授权学者 | [我的账号](http://127.0.0.1:5173/account) → 已授权门户 | 修改简介、兴趣和主页，提交成果补录或纠错申请 |
| 管理员 | [认领审核](http://127.0.0.1:5173/admin/claims) · [成果复核](http://127.0.0.1:5173/admin/reviews) · [账号管理](http://127.0.0.1:5173/admin/accounts) | 核验证据、处理候选重复和来源变更、管理账号状态 |

**读图提示**　机构排名排除模拟成果，同一成果在每家署名机构只计一次。学者合作网络仅展示至少有两项共同成果的连线。概览页另有标记为「固定样例」的许可撤回演示。

### 账号与管理员

[注册普通账号](http://127.0.0.1:5173/register)时，用户名以字母开头，长度 3～40 位，密码 12～128 位。首次初始化本地管理员时运行下方命令，按提示输入两次密码。没有默认管理员密码。

```powershell
.\scripts\create-admin.cmd --login-name admin
```

<details>
<summary><strong>门户认领与维护</strong>　用申请人和管理员两个账号走完审核</summary>

1. 申请人从未认领的门户提交姓名、机构、邮箱、说明和 1～5 个 HTTPS 证明链接。证明材料只对申请人和管理员可见，不支持附件上传。
2. 管理员核验证据，必要时要求补件。验证通过后再审核，填写处理意见。管理员不能自审。
3. 审核通过后，申请人无需重新登录即可维护对应门户。学者角色和具体门户的授权分别校验。
4. 用访客身份核对公开信息。账号停用会撤销全部会话，重新启用后需重新登录。

初始化命令不会把已有普通账号提升为管理员。详见[账号与权限](docs/authentication.md)和[认领状态与事务](docs/claims.md)。

</details>

### 管理员采集任务

只有需要管理小批量任务时才开启此入口。若已启动，先停止本地服务，然后在同一窗口执行以下命令。

```powershell
$env:VITE_COLLECTION_TASKS = 'true'
.\scripts\start-local.cmd
```

空库先[登记获准来源](docs/p02-collection-tasks.md#接入与运行)。管理员打开[采集任务](http://127.0.0.1:5173/admin/collection-tasks)，创建任务并查看状态。**打开页面不会启动执行器**。确认可以处理当前开发库的待执行任务后，再从仓库根目录另开终端运行执行器。

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m app.collection_executor
Pop-Location
```

### 管理员人工复核

在「成果复核」核对当前版本、来源和变更提案。批准重复候选时只追加来源，驳回来源变更时保留原公开版本。接口为 `GET /api/admin/reviews`，写入需要同源会话、客户端标识和 CSRF 令牌。详见[人工复核](docs/p06-reviews.md)。

### 管理员审计查询

管理员登录后可用 `GET /api/admin/audit-logs` 按时间、操作者和结果分页查询。查看[请求示例](docs/p01-integration.md#二阶段管理员审计查询)及[隔离库日志保护验证](docs/p03-p0.md)。

## 开发导航

| 开发环节 | 代码入口 | 说明与样例 |
| :--- | :--- | :--- |
| 页面与路由 | [Vue 3 + TypeScript](frontend/src/App.vue) · [路由](frontend/src/router/index.ts) · [API 客户端](frontend/src/api.ts) | [前端调试](frontend/README.md) · [采集页面交接](docs/p10-collection-handoff.md) |
| 接口与数据库 | [FastAPI 入口](backend/app/main.py) · [迁移目录](backend/migrations/) | [设计基线](docs/baseline.md) · [模块 SPEC](docs/specs.md) · [OpenAPI](docs/openapi.json) |
| 采集与导入 | [在线采集](backend/app/collect.py) · [批量导入](backend/app/batch_import.py) | [论文采集](docs/collection-03.md) · [多分片对账](docs/p04-phase3-import.md) · [任务响应](docs/examples/task.json) |
| 清洗与复核 | [质量规则](backend/app/quality.py) · [候选匹配](backend/app/matching.py) · [复核](backend/app/reviews.py) | [质量联调](docs/p05-quality.md) · [分类样例](docs/examples/catalog.json) |
| 检索与统计 | [成果查询](backend/app/search.py) · [学者与机构](backend/app/discovery.py) · [统计快照](backend/app/statistics.py) | [检索设计](docs/p07-search.md) · [准确率验收](docs/p03-p0.md) |

**团队协作**　[Issues](https://github.com/hint314/Academic-Achievement-Sharing-Platform/issues) · [待审 PR](https://github.com/hint314/Academic-Achievement-Sharing-Platform/pulls) · [阶段记录](docs/implementation.md) · [第一阶段分工](docs/parallel.md) · [日志模板](开发日志/_模板.md) · [填写示例](开发日志模板.md)

## 验证

[GitHub Actions](.github/workflows/verify.yml) 在面向 `main` 的 PR 和主线推送时检查接口契约、前端构建、离线脚本、临时 MySQL 后端回归、Chromium 页面及审核写入。后端 app 行覆盖率门槛为 80%。在对应运行的 Artifacts 下载前端制品、JUnit 和覆盖率报告，保留 14 天。工作流不执行采集或部署。

**契约与前端构建**　安装依赖后即可运行，无需启动 MySQL。

```powershell
.\.venv\Scripts\python.exe backend/contract.py
npm.cmd --prefix frontend run build
```

**后端与浏览器回归**　先启动项目本地 MySQL。测试使用随机命名的临时库，结束后回收。浏览器脚本还会启动独立端口的前后端并生成测试账号。只在隔离环境运行。

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m pytest tests -q
Pop-Location
$env:VITE_COLLECTION_TASKS = 'true'
.\.venv\Scripts\python.exe scripts/test-browser.py
```

<details>
<summary><strong>专项检查与验收记录</strong></summary>

- **接口变更**　同步请求、响应、权限、调用方和测试。评审后执行 `.\.venv\Scripts\python.exe backend/contract.py --write`，检查 `git diff -- docs/openapi.json` 后重新校验。快照由脚本生成。
- **仅测复核与集成**　在 `backend` 目录运行 `..\.venv\Scripts\python.exe -m pytest tests/test_reviews.py tests/test_integration.py -q`。
- **浏览器**　完整流程使用 Edge，输出位于 `runtime/browser-qa`。直接执行 `npm.cmd --prefix frontend run test:e2e` 时，未提供隔离账号的用例可能跳过。
- **历史结果**　[第一阶段验收](docs/p11-acceptance.md) · [二阶段集成](docs/implementation.md#二阶段集成) · [工程实践](docs/p03-acceptance.md) · [三项 P0 与人工盲标](docs/p03-p0.md)。[期末复验](docs/final-acceptance.md)使用固定 500 篇、20 条查询，两种排序分别复算的人工 Precision@10 均为 **0.980**。

</details>

## 常见问题

### 多副本与版本升级

默认数据目录为 `%LOCALAPPDATA%\AASP\mysql`，不同工作副本可能指向同一位置。为**全新副本**首次建库时，可在启动前运行以下命令，并在每次启动和停止时沿用同一设置。两个实例不能同时占用 33077 端口。

```powershell
$env:AASP_MYSQL_DATA = Join-Path $PWD.Path 'runtime\mysql'
```

已有副本应保留原数据目录及匹配的 `.env`。升级前先停止服务，再启动以应用迁移。旧分支应使用各自的库，不要删除历史迁移或清空已有数据。自备 MySQL 时，按 [.env.example](.env.example) 配置 `DATABASE_URL`，激活虚拟环境后，在 `backend` 目录依次运行 `python -m app.cli migrate` 和 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`，另按[前端指南](frontend/README.md)启动网页。

| 遇到的情况 | 先检查 |
| :--- | :--- |
| 网页打不开 | 查看 `runtime/ui-error.log` 和 `runtime/api-error.log`，确认 5173、8000 端口没有被占用 |
| 提示数据库目录或凭据不匹配 | 核对 `AASP_MYSQL_DATA`、`.env` 和 33077 端口对应的实例，保留原凭据 |
| 没有采集菜单或任务一直等待 | 确认管理员身份，启用前端开关后重启前端，再检查执行器和来源许可 |
| 外部来源请求失败 | 查看[来源说明](docs/data-sources.md)，核对 `OPENALEX_API_KEY`、`AASP_HTTP_PROXY` 和来源配额 |

`.env`、`runtime`、私密证明材料和未脱敏日志均留在本机。
