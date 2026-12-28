# 2 号 · 采集任务与执行器

FR-01～05 · @pxr · `feat/p02-collection-tasks` · 基线 `main@e8ec03f`

本模块交付独立的 FastAPI 路由和 MySQL 后台执行进程。默认应用已注册全部八个操作。接口对照 [10 号移交说明](p10-collection-handoff.md)，本机验证见 [开发日志](../开发日志/pxr.md)。

## 用固定样本验收

在仓库根目录打开 PowerShell，首次安装依赖按 [README](../README.md) 操作。下列测试会创建临时 MySQL 库，结束后清理。外部请求已替换为本地样本，无需 API 密钥。

```powershell
./scripts/start-local.ps1 -NoWeb
Push-Location backend
../.venv/Scripts/python.exe -X utf8 -m pytest tests/test_collection_tasks.py -v --basetemp=../runtime/tmp-$([guid]::NewGuid().ToString("N"))
Pop-Location
```

重点演示 `test_resume_after_pause_timeout_and_crash`。每页两条，第一页提交一条后暂停，恢复后处理第二条。第二页首次请求超时，模拟时钟前进一分钟后重试。第三条提交后模拟旧进程失联，租约过期后新进程处理第四条。最终核对同一个 `run_id` 的四个来源 ID，要求各出现一次。另一个用例 `test_failure_before_commit_reuses_snapshot_on_retry` 在第二条写入后、提交前抛出异常，手动重试只重做第二条。

## 第三阶段 · 本地增量调度

单次调度只消费管理接口已创建的在线任务。沿用队列的到期判断、同来源限频、90 秒租约和分页检查点。未设置 `scheduled_at` 的待执行任务立即就绪。已有接口不新增排期字段，定时样例在隔离库内设置到期时间。

默认关闭。仅当进程环境变量 `AASP_SCHEDULER_ENABLED=1` 且显式调用 `--schedule-once` 时检查一次队列并退出。不会安装系统定时任务。整个库的在线队列在一个 UTC 自然分钟内最多自动认领一个任务。空队列和未到期不占窗口。并发触发由 MySQL 命名锁串行检查，窗口随租约一起写入 `checkpoint.schedule_window`，数据库连接重建后仍有效。跨分钟仍须满足来源等待期。

从仓库根目录运行以下演示，需要本机测试 MySQL。使用固定时钟、模拟来源和临时库，测试结束后自动清理隔离库。

```powershell
Push-Location backend
try {
    ../.venv/Scripts/python.exe -X utf8 -m pytest tests/test_collection_tasks.py -q -k test_schedule_ --log-cli-level=INFO --log-disable=httpx --basetemp=../runtime/tmp-$([guid]::NewGuid().ToString("N"))
} finally { Pop-Location }
```

| 模拟场景 | 核对结果 |
| --- | --- |
| 两个来源均在 10:00 到期 | 09:59 不认领，10:00 连续触发及同分钟重连仅自动认领第一个任务。原有手动入口仍可执行第二个任务 |
| 两个执行器同时触发 | 只有一个获得任务。关闭开关后下一分钟不认领，再启用后可继续 |
| 分页暂停与进程中断 | 暂停期间不拉新页，恢复后等旧租约到期，按偏移 0、1 各取一次，共处理两条 |
| 请求发出后暂停 | 迟到响应不入库，保持 PAUSED，恢复后从偏移 0 重新获取 |
| 预约限频后、派发前暂停或停止（两例） | 重新核对状态、租约及来源许可，分别保留 PAUSED、STOPPED，调用来源次数为零 |
| OpenAlex、DBLP 返回 429（两例） | 在 HTTP 传输层模拟响应，经两条来源适配器读取 Retry-After。当前任务保持 FAILED，同源下一任务第 119 秒仍等待，第 120 秒可执行 |

2026-12-24 在本地 MySQL 8.0.45 隔离库中，以上 8 项均通过。下方摘录分页暂停与租约恢复用例的执行器日志。两次调用之间，管理员暂停后恢复了任务，执行器在认领后中断。旧租约过期前没有新请求。

```text
调度窗口 2026-12-24T09:59Z 任务 1 已认领 RUNNING
调度窗口 2026-12-24T09:59Z 任务 1 状态 RUNNING offset=1 index=0
调度窗口 2026-12-24T10:01Z 任务 1 已认领 RUNNING
调度窗口 2026-12-24T10:01Z 任务 1 状态 SUCCEEDED offset=2 index=0
```

另用三个独立 Python 进程访问同一临时库，在 10:00 同时调用单次调度。两个来源各有一个就绪任务，只有一个进程认领成功。同分钟重启后任务保持一条 SUCCEEDED、一条 PENDING，10:01 再次调用后两条均为 SUCCEEDED。时钟和来源响应均为模拟值。

### 单独复现暂停与限流

从仓库根目录运行。第一组覆盖预约后的控制指令和请求中的暂停，第二组覆盖两个来源的限流响应及 HTTP 日期解析。每组使用独立临时目录。

```powershell
Push-Location backend
try {
    foreach ($case in @('schedule_control_after_reservation or schedule_pause_during_fetch', 'schedule_rate_limit or rate_limit_delays')) {
        $tempDir = "../runtime/tmp-$([guid]::NewGuid().ToString('N'))"
        ../.venv/Scripts/python.exe -X utf8 -m pytest tests/test_collection_tasks.py -v -k $case --log-cli-level=INFO --log-disable=httpx --basetemp=$tempDir
        if ($LASTEXITCODE -ne 0) { throw "专项验证失败 $case" }
    }
} finally { Pop-Location }
```

本地两组分别通过 3 项和 6 项。两条来源的模拟限流日志均显示 09:59Z 第一项任务进入 FAILED，错误码为 RATE_LIMITED。10:00:59Z 请求总数仍为 1，10:01Z 第二项任务进入 SUCCEEDED，请求总数为 2。时间均为 UTC。

调度派发以预约提交后的第二次租约核验为界。此前已生效的暂停、停止会阻止本次派发。通过核验的请求可能继续执行，保存响应前再检查一次租约。已预约的来源间隔仍然生效。

### 本机单次执行

已配置项目虚拟环境及本机 MySQL 后，从仓库根目录运行。默认演示关闭状态。要实际处理一个就绪任务，先确认本机队列和来源访问许可，再把下方开关改成 `1`。退出后还原终端原有设置。

```powershell
Push-Location backend
try {
    $previous = $env:AASP_SCHEDULER_ENABLED
    $env:AASP_SCHEDULER_ENABLED = '0'
    ../.venv/Scripts/python.exe -X utf8 -m app.collection_executor --schedule-once
} finally {
    $env:AASP_SCHEDULER_ENABLED = $previous
    Pop-Location
}
```

认领成功仅表示本轮获取了任务，完成情况以日志中的状态和管理接口详情为准。

暂停自动调度时将调用环境中的开关设为 `0`，或停止后续调用。暂停正在执行的单个任务仍使用管理页。原有手动 `--once` 和无参数常驻模式独立工作，不受分钟窗口约束。若只需定时处理，请勿同时启动常驻模式。回退时停用单次调度，恢复原执行器即可，保留任务与检查点，无需回退表结构。

## 接入与运行

1. 启动时通过项目迁移器执行 [102_01](../backend/migrations/102_01_collection_tasks.sql)。只有任务接口创建的任务会被执行器领取。
2. `app.main:app` 和 `create_app()` 均已挂载采集路由。测试和本地启动直接使用默认应用，重复传入同一路由会触发冲突检查。
3. 按 [README](../README.md#管理员采集任务) 设置前端开关并启动项目。管理员访问 `/admin/collection-tasks`，可从 [OpenAPI](openapi.json) 核对请求和响应。

另开一个终端，从仓库根目录进入 `backend` 运行执行器。空库的来源列表为空。仅在确认许可和访问条件后执行对应的登记命令。登记复用 CLI 的 `ensure_context`，不会重新启用被停用或撤销许可的来源。已有来源可跳过登记。

```powershell
Set-Location backend
# 按需选择已核准的来源
# ../.venv/Scripts/python.exe -m app.collection_executor --init-source openalex
# ../.venv/Scripts/python.exe -m app.collection_executor --init-source dblp
../.venv/Scripts/python.exe -m app.collection_executor
```

本轮建议只运行一个常驻执行器，按来源访问条件控制频率。加 `--once` 最多处理一个就绪任务，执行后的业务结果以任务详情为准。没有执行器时新任务保持待执行。常驻进程按 Ctrl+C 退出。整个演示结束后从仓库根目录运行 `./scripts/stop-local.ps1` 关闭项目本地服务。

## 供 10 号核对的接口

全部路径以 `/api/admin` 开头，要求有效管理员会话。写请求使用 JSON，发送 `X-AASP-Client: web` 和当前会话的 `X-CSRF-Token`，复用现有同源校验。

| 方法 | 路径 | 返回或条件 |
|---|---|---|
| GET | `/collection-sources` | 200，`items` 含字符串 `source_id` 和 `name`，只列已启用、许可通过、名称和地址符合内置适配器的来源 |
| GET | `/collection-tasks` | 200，`items` 按任务号倒序返回全部后台任务，空列表为 `{"items":[]}` |
| POST | `/collection-tasks` | 202，创建或重放同一任务 |
| GET | `/collection-tasks/{task_id}` | 200，完整详情 |
| POST | `/collection-tasks/{task_id}/pauses` | RUNNING 或 RETRYING → PAUSED，清除下次重试时间，保留重试次数和检查点 |
| POST | `/collection-tasks/{task_id}/resumptions` | PAUSED → PENDING，等待执行器接管 |
| POST | `/collection-tasks/{task_id}/stops` | PENDING、RUNNING、PAUSED 或 RETRYING → STOPPED，不可再恢复 |
| POST | `/collection-tasks/{task_id}/retries` | FAILED → PENDING，清零重试次数，保留已提交的进度 |

创建请求示例使用来源列表返回的编号。关键词去首尾空格后为 1～200 字符，采样上限为 1～25 的整数。

```json
{"source_id":"1","request_key":"demo-create-001","parameters":{"query":"software engineering","limit":10}}
```

详情示例中 `task_id` 是任务号，`run_id` 是批次号。按页面和并行方案使用 `task_id`，与当前 [SPEC](specs.md) 规划段的 `id` 差异待 1 号统一。未知总量使用 null，空批次为 0，上限不代表实际总量。已处理条数为四类计数之和。

```json
{
  "task_id":"42","source_id":"1","run_id":"69afdc80-79cd-42f7-bb63-e6c99b087211",
  "version":"4","status":"RUNNING","processed":1,"total":3,"error_code":null,
  "progress":{"published":1,"unchanged":0,"review_required":0,"failed":0}
}
```

四个动作都提交最新详情中的版本，成功均返回 200 和当前任务完整详情。相同操作者重发同一键和内容不会重复执行。键被用于不同内容、版本过期或动作不允许时返回 409，页面重新查询详情。

```json
{"expected_version":"4","command_key":"demo-pause-001"}
```

| HTTP 状态 | 示例 |
|---|---|
| 401 | `{"detail":"请先登录"}` |
| 403 | `{"detail":"此操作需要管理员权限"}` |
| 404 | `{"detail":"采集任务不存在"}` |
| 409 | `{"detail":"任务版本或状态已变化，请刷新后重试"}` |
| 422 | `{"detail":"来源未启用、未获许可或不支持采集"}` |

## 进度和失败处理

- 复用现有 OpenAlex、DBLP 小批论文采样。真实适配器一次获取一批，分页故障由固定样本模拟。每页先持久化，再将每条数据库写入、进度和检查点放入同一事务。原始文件沿用既有内容哈希命名，回滚后可能保留未引用的文件。
- 对正在运行的任务使用 90 秒租约。暂停或停止使旧租约立即失效。已发出的网络请求可能稍后才返回，写入前再次校验任务、租约和来源。成功或停止清除缓存页。暂停和失败保留可恢复的页。
- 超时、网络异常、来源 5xx 等可恢复错误分别等待 1、2、4、8 分钟，耗尽后 FAILED。OpenAlex 和 DBLP 的 429 保留响应头，执行器按 `Retry-After` 的秒数或 HTTP 日期设置同源等待期，缺失或无效时回退到 60 秒，同时保留更晚的来源限频时间。遇 `RATE_LIMITED` 或交互验证时当前任务转为 FAILED，管理员核对后可手动重试。来源失效返回 `SOURCE_DISABLED`。失败详情仅包含脱敏错误码。
- 单行校验失败回滚该行，计入 `failed`，在检查点的 `invalid_rows` 记录从 1 开始的位置。批次处理完毕可显示 SUCCEEDED 和 `RECORD_INVALID`，验收时仍须核对失败数。任务级故障保留最后提交的检查点。
- 回退时先停止收取新任务，再核对运行中的任务、暂停或停止执行器，撤去路由与菜单，保留迁移和历史记录。原命令行导入入口可独立使用。
