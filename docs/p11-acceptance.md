# 11 号阶段验收记录

2026-12-19 · 业务基线 `c81f085` · 验收用例 `7e75976` · 补丁分支 `fix/p11-integration`

**阶段结论**　已接入的采集、清洗、导入、检索、统计、门户与认领流程通过本轮检查。成果人工复核的正式页面和接口尚待接入，保留专项补测。当前结果只覆盖[四天计划](parallel.md)，万条规模、P95 性能及云部署另行验收。

环境为 Windows、Python 3.11.9、MySQL 8.0.45、Node.js 24.15.0 和 Edge 159.0.4402.55。测试使用临时数据库和独立服务端口。500 条批量数据、1 条在线查询和固定样本使用不同的库，不能相加作为成果总量。

## 集成补丁回归

本轮累计 **148 项通过，另有 10 个子测试通过**。常规后端 114 项、离线快照 3 项、OpenAlex 在线采集 1 项、Edge 30 项。补齐非文本标题的对账后重跑了常规后端与离线快照，覆盖 1,811 / 2,186 行（**82.85%**），含暂缓测试的 `reviews.py`。其余结果沿用本轮前一次执行记录。

500 条论文首次发布 500 条，重放 500 条均为未变化。独立在线任务另发布并查回 1 条。临时库剩余 0 个。前端类型检查、生产构建和接口快照核对通过。成果人工复核仍按文末清单补测。

| 涉及模块 | 复现条件 | 修复后的预期与验证方式 |
|---|---|---|
| 4 号批量导入 | 清单摘要与文件不符、显式为空或 JSONL 带 BOM | 在连接数据库前拒绝整批。未提供摘要的旧清单仍可导入 |
| 2、4、5 号采集与清洗 | 作者重复列出同一机构，或同批存在异常元数据 | 按作者去重，保留不同作者与同一机构的关系。异常机构及非文本标题逐行拒绝，检查质量报告和导入回执一致，后续有效记录正常发布 |
| 2、10 号任务管理 | 第一页提交后，第二页超时等待重试 | 管理员可在等待期间暂停。模拟时钟验证到期不自动启动，恢复沿用原任务进度和重试次数。浏览器以模拟响应验证操作及提示 |
| 7 号检索 | 打开含两个 `field_id` 的链接，输入新关键词但不提交，翻页并刷新 | 浏览器拦截请求检查两个领域和已提交的关键词。改选单一领域后回到第一页 |

## 补丁前的基线结果

| 检查 | 实测结果 | 验收依据 |
|---|---|---|
| 契约与构建 | 27 条路径、30 个操作与快照一致。前端类型检查和生产构建通过 | 启用采集管理页。契约检查只覆盖已注册的接口 |
| 常规后端 | 106 项通过，另有 10 个子测试通过 | 账号、门户认领、权限、迁移、采集恢复、批量导入、清洗、领域检索及公开链路 |
| Edge 浏览器 | 28 项通过，0 项失败 | 真接口创建、停止任务及刷新，普通账号被拒。任务异常状态与部分布局测试使用模拟响应 |
| 显式专项 | 离线 3 项、在线 1 项通过 | 快照批次、单篇 CLI 及模拟 429、快照任务、在线任务。与常规测试分开计数 |
| 真实快照 | 10 批，每批 50 条，500 个独立作品 ID、500 个独立 DOI | 根据 3 号脚本的两个固定分片重建，逐批复现并比对原始文件 |
| 清洗与重放 | 首次发布 500 条，逐行对账 500 条 MATCH。重放新增 0 条，500 条 UNCHANGED | 两轮的原始记录、来源修订、ETL 编号一致。500 份原始证据逐条核验内容和摘要 |
| 检索与统计 | 500 条记录分页读取，5 页无重复。51 个年份、399 个主领域，最大领域 9 条 | 从原始行独立计算分布，核对全库概览、组合检索、来源链接与作者门户 |
| 来源许可撤销 | 公开检索与统计均归零，抽查详情返回 404，作者门户成果列表清空 | 只修改该用例临时库中的唯一来源许可 |
| 管理员任务 | 使用快照回放及真实联网各完成一次，均发布 1 条，可从领域和年份检索到来源 | 正式 FastAPI 路由和执行器。快照用例替换外部读取，在线用例直接查询 OpenAlex，查询词 `knowledge graph`，上限 1 条 |

常规后端、显式专项与浏览器共 138 项通过，另有 10 个后端子测试。Starlette 报告测试客户端的 httpx 弃用警告，未导致失败。测试结束后核对 MySQL，临时验收库剩余 0 个。

桌面和手机截图均使用模拟数据。已检查[领域筛选桌面版](../开发日志/p11/search-1366.png)、[390px 筛选页](../开发日志/p11/search-390.png)、[任务管理桌面版](../开发日志/p11/collection-desktop.png)和[390px 任务页](../开发日志/p11/collection-mobile.png)。截图用于核对布局，真实采集结果以执行器状态及公开接口断言为准。

## 复验步骤

从仓库根目录使用 Windows PowerShell。首次安装依赖按 [README](../README.md#本机启动) 操作。使用项目本地 MySQL，保留 `.env` 在本机。若已有服务正在使用，沿用该实例。新机器执行下方启动命令会按项目脚本初始化或迁移开发库。验收程序只向独立测试库写入样本。

### 1. 常规回归

```powershell
$env:PYTHONUTF8 = '1'
$env:VITE_COLLECTION_TASKS = 'true'
.\scripts\start-local.cmd -NoWeb
.venv/Scripts/python.exe backend/contract.py
npm.cmd --prefix frontend run build
Push-Location backend
../.venv/Scripts/python.exe -m pytest tests -q --ignore=tests/test_reviews.py --junitxml=../runtime/p11-core.xml
Pop-Location
.venv/Scripts/python.exe scripts/test-browser.py --defer-reviews
```

两处排除参数仅针对成果人工复核，门户认领审核照常执行。各步骤需检查退出码。浏览器脚本自行启动和回收临时 API、Vite 与测试库，截图写到 `runtime/browser-qa/`。检查本轮时间戳，避免引用上次遗留截图。

### 2. 真实批次与可重复演示

首次使用[采集脚本](collection-03.md)生成输入。若已存在完整的 `runtime/p11-input` 和 `runtime/openalex-cache`，跳过第一条命令，直接执行验收。已有分片缓存时可在采集命令中加 `--offline`。若固定分片轮换或获取受限，使用组内留存且摘要一致的缓存，保留失败记录。

```powershell
.venv/Scripts/python.exe scripts/collect_papers.py --count 500 --output runtime/p11-input
$env:AASP_P11_LIVE = '0'
Push-Location backend
../.venv/Scripts/python.exe -m pytest tests/p11_acceptance.py -v -s --junitxml=../runtime/p11-snapshot.xml
Pop-Location
```

[专项用例](../backend/tests/p11_acceptance.py)需显式指定文件，常规回归无需下载数据。验收前自动调用 `verify_papers.py` 核对缓存和批次。原始文件、回执、包含主机名的测试报告和临时库凭据不提交 Git。

### 3. 在线采集抽验

仅在来源允许且网络可用时执行。该命令额外发起一次真实查询，使用新的临时库。服务限流、网络错误或返回数据变化时保留错误码并核对来源，不能用快照结果代替。

```powershell
Push-Location backend
try {
    $env:AASP_P11_LIVE = '1'
    ../.venv/Scripts/python.exe -m pytest tests/p11_acceptance.py -k live -qs --junitxml=../runtime/p11-live.xml
} finally {
    $env:AASP_P11_LIVE = '0'
    Pop-Location
}
```

### 4. 补丁前的后端行覆盖率

coverage.py 7.18.0 对 `backend/app` 统计可执行语句，合并常规后端与 3 项快照专项。在线查询、浏览器测试不参与覆盖率。包含暂缓测试的 `reviews.py` 在内，共覆盖 1,771 / 2,146 行，**82.53%**。按[工程验收要求](specs.md#工程验收)，已有至少三个核心模块行覆盖率达到 80%。

| 模块 | 覆盖行 / 可执行行 | 行覆盖率 |
|---|---:|---:|
| 账号与权限 auth.py | 243 / 254 | 95.67% |
| 门户认领 claims.py | 238 / 252 | 94.44% |
| 采集 collect.py | 200 / 221 | 90.50% |
| 采集执行器 collection_executor.py | 127 / 154 | 82.47% |
| 批量导入 batch_import.py | 140 / 155 | 90.32% |
| 清洗 quality.py | 241 / 259 | 93.05% |
| 领域检索 search.py | 22 / 22 | 100% |
| 统计 statistics.py | 29 / 29 | 100% |
| 命令行 cli.py | 24 / 39 | 61.54% |
| 成果人工复核 reviews.py | 0 / 250 | 待补测 |

下方命令在独立 PowerShell 窗口执行。首次测量在 `runtime/p11-tools` 单独安装工具，已有同版本可跳过安装。两轮 pytest 分开运行，第二轮追加覆盖数据。每一步成功后再继续。

```powershell
.venv/Scripts/python.exe -m pip install --no-deps --target runtime/p11-tools coverage==7.18.0
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = (Resolve-Path runtime/p11-tools).Path
$env:COVERAGE_FILE = "$PWD/runtime/p11-lines.db"
$env:AASP_P11_LIVE = '0'
Push-Location backend
../.venv/Scripts/python.exe -m coverage run --source=app -m pytest tests -q --ignore=tests/test_reviews.py
../.venv/Scripts/python.exe -m coverage run --append --source=app -m pytest tests/p11_acceptance.py -q -s
../.venv/Scripts/python.exe -m coverage report --precision=2
../.venv/Scripts/python.exe -m coverage json -o ../runtime/p11-coverage.json
../.venv/Scripts/python.exe -m coverage html -d ../runtime/p11-coverage-html
Pop-Location
```

打开 `runtime/p11-coverage-html/index.html` 查看逐行证据。仅在项目服务由本次复验启动且无需继续使用时执行 `.\scripts\stop-local.cmd`。

## 演示顺序

1. 先展示固定快照的 500 组唯一标识和重放结果，再说明质量报告怎样按原始行号对账。执行 `scripts/p05_demo.py` 时注明默认使用模拟异常批次。
2. 按 [README](../README.md#管理员采集任务) 开启采集页面和执行器，使用已有演示管理员与许可有效的来源。展示任务编号、进度和最终状态，核对实际发布数。执行器未启动时任务保持待执行。现场受限时改演示已核验的快照流程并说明原因。
3. 在有公开数据的演示库中选择一项实际存在的领域和年份，打开详情，核对来源，进入作者门户。清空条件后查看概览，说明概览统计全库公开成果。临时测试库已清理，演示库不会自动出现 500 条论文。
4. 展示普通账号访问采集页面被拒、申请认领及管理员审批的回归结果。演示只用测试账号和模拟证明材料。

## 人工复核接入后补测

目前仅确认入口缺失。本轮排除 `test_reviews.py` 和 `reviews.spec.ts`。先由 1 号挂载正式接口并更新契约，9 号接入管理员路由与导航，6 号核对业务规则。11 号依据[复核交接说明](p06-reviews.md)完成以下验证。

- [ ] 不注入临时路由、不拦截复核接口，验证管理员从导航进入队列，匿名及普通用户分别被拒绝。
- [ ] 在隔离库分别构造 DOI 重复与来源修订，核对批准后的来源、检索与统计，确认驳回保留旧版。
- [ ] 验证版本冲突、重复提交、审计回滚、来源撤权及手机布局。
- [ ] 去掉 `--ignore` 和 `--defer-reviews`，再跑常规回归、显式专项和覆盖率。现有独立模块测试仍需另加正式路由联调用例，记录新提交和结果。
