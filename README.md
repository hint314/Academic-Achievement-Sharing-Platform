[![知源 · AASP 学术成果分享平台](docs/aasp-banner.svg)](https://1.92.139.253/)

<p align="center">
  <strong><a href="https://1.92.139.253/">找成果</a></strong> · <a href="https://1.92.139.253/?finder=1">找学者</a> · <a href="https://1.92.139.253/graph">看图谱</a> · <a href="https://1.92.139.253/overview">看统计</a>
</p>

**知源（AASP）** 收录论文、专利、科研项目和获奖成果。从一项成果找到作者与署名机构，或从学者门户了解其研究方向和合作网络。

**公网访问**　[https://1.92.139.253/](https://1.92.139.253/)<br>
访客可直接检索，无需安装或登录。已有账号可[登录知源](https://1.92.139.253/login)，首次使用可[注册普通账号](https://1.92.139.253/register)。

[本机启动](#本机启动) · [开发导航](#开发导航) · [验证](#验证) · [常见问题](#常见问题)

## 检索示例

**[查看诺贝尔奖获奖成果 →](https://1.92.139.253/?q=Nobel&achievement_type=award)**

1. 打开示例，页面已填入 `Nobel` 并选中「获奖」。按年份从新到旧排列，点击一条标题，查看年份和来源。
2. 回到列表，点「清空筛选」，输入另一项成果的题名或学者姓名。可按领域、年份、全文获取方式、署名机构和来源缩小范围。手机上可展开「年份、全文、机构与来源」。
3. 要区分同名作者，切换到[找学者](https://1.92.139.253/?finder=1)，再按署名机构或研究领域筛选，进入学者门户查看公开成果。

**按类型浏览**　[论文](https://1.92.139.253/?achievement_type=paper) · [专利](https://1.92.139.253/?achievement_type=patent) · [科研项目](https://1.92.139.253/?achievement_type=project) · [获奖](https://1.92.139.253/?achievement_type=award)

截至 2026 年 12 月 30 日，公开检索共返回 **1,000,004 项**，其中论文 905,016 项、专利 76,413 项、科研项目 18,223 项、获奖 352 项。当前数量以[数据概览](https://1.92.139.253/overview)为准。公开条目可查看题录，全文获取取决于来源许可。

## 功能演示

[![知源线上关系图谱，围绕一篇图神经网络综述查看关联论文与详情](docs/graph-preview.png)](https://1.92.139.253/graph)

打开[关系图谱](https://1.92.139.253/graph)，选择「论文关联」「学者合作」或「机构合作」。点选节点查看对应条目，手机上也可以切换到「仅看列表」。

- **访客**　浏览公开成果和学者门户，在[数据概览](https://1.92.139.253/overview)查看年度分布、研究领域与机构排名。
- **注册用户**　登录后使用[我的书房](https://1.92.139.253/account)。在学者门户发起认领，通过[我的认领](https://1.92.139.253/claims)跟进申请、补件或撤回。
- **已获授权的学者**　在本人门户维护简介、研究兴趣和主页，申请补录成果或纠正归属。
- **管理员**　核对认领证据、复核成果和管理账号。普通注册不会取得管理权限。

**读图提示**　机构排名排除模拟成果，同一成果在每家署名机构只计一次。学者合作网络仅展示至少有两项共同成果的连线。概览页另有标记为「固定样例」的许可撤回演示。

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

## 本地账号与审核演练

以下步骤仅用于本机开发库，线上访客无需执行。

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

从[文档中心](docs/README.md)按任务找资料。提交改动前先读[团队协作规范](团队协作规范.md)和 [AI 开发约定](AGENTS.md)。

- **页面和交互**　[应用入口](frontend/src/App.vue) · [路由](frontend/src/router/index.ts) · [API 客户端](frontend/src/api.ts) · [前端指南](frontend/README.md)
- **服务和数据**　[FastAPI](backend/app/main.py) · [数据库迁移](backend/migrations/) · [设计基线](docs/baseline.md) · [模块 SPEC](docs/specs.md) · [OpenAPI](docs/openapi.json)
- **团队协作**　[Issues](https://github.com/hint314/Academic-Achievement-Sharing-Platform/issues) · [待审 PR](https://github.com/hint314/Academic-Achievement-Sharing-Platform/pulls) · [阶段记录](docs/implementation.md) · [开发日志](开发日志/)

### 合并后如何上线

[查看主线检查](https://github.com/hint314/Academic-Achievement-Sharing-Platform/actions/workflows/verify.yml) · [发布条件与回退](deploy/README.md)

GitHub Actions 验证代码。ECS 在上一轮检查结束约 5 分钟后检查最新 `main`，只为通过主线 CI 的应用变更构建候选版本。预热、健康检查和版本复核通过后才切换流量。网络中断时自动重试，整轮失败会保留现网，下一轮重新检查。

纯文档和测试改动无需切换应用。数据库迁移、Python 依赖和工作流变化需要人工核对。发布控制器单独安装，合并代码不会自动替换它。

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

### 在线访问

- **打不开网站**　确认使用完整的 HTTPS 地址，保留结尾的斜杠。若浏览器提示证书异常，请停止登录并联系维护者。
- **列表没有结果**　先清空筛选，检查是否还限定了成果类型、年份或机构。查人时可直接切换到「找学者」。
- **登录后没有管理入口**　普通账号与管理员权限分开。维护学者门户还需通过该门户的认领审核。

### 多副本与版本升级

默认数据目录为 `%LOCALAPPDATA%\AASP\mysql`，不同工作副本可能指向同一位置。为**全新副本**首次建库时，可在启动前运行以下命令，并在每次启动和停止时沿用同一设置。两个实例不能同时占用 33077 端口。

```powershell
$env:AASP_MYSQL_DATA = Join-Path $PWD.Path 'runtime\mysql'
```

已有副本应保留原数据目录及匹配的 `.env`。升级前先停止服务，再启动以应用迁移。旧分支应使用各自的库，不要删除历史迁移或清空已有数据。自备 MySQL 时，按 [.env.example](.env.example) 配置 `DATABASE_URL`，激活虚拟环境后，在 `backend` 目录依次运行 `python -m app.cli migrate` 和 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`，另按[前端指南](frontend/README.md)启动网页。

### 本地排障

- **网页打不开**　查看 `runtime/ui-error.log` 和 `runtime/api-error.log`，确认 5173、8000 端口没有被占用
- **提示数据库目录或凭据不匹配**　核对 `AASP_MYSQL_DATA`、`.env` 和 33077 端口对应的实例，保留原凭据
- **没有采集菜单或任务一直等待**　确认管理员身份，启用前端开关后重启前端，再检查执行器和来源许可
- **外部来源请求失败**　查看[来源说明](docs/data-sources.md)，核对 `OPENALEX_API_KEY`、`AASP_HTTP_PROXY` 和来源配额

`.env`、`runtime`、私密证明材料和未脱敏日志均留在本机。
