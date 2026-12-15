# 2 号 · 采集任务与执行器

FR-01～05 · @pxr · `feat/p02-collection-tasks` · 基线 `main@e8ec03f`

本模块交付独立的 FastAPI 路由和 MySQL 后台执行进程。默认应用和前端导航仍由集成人员维护。接口对照 [10 号移交说明](p10-collection-handoff.md)，本机验证见 [开发日志](../开发日志/pxr.md)。

## 用固定样本验收

在仓库根目录打开 PowerShell，首次安装依赖按 [README](../README.md) 操作。下列测试会创建临时 MySQL 库，结束后清理。外部请求已替换为本地样本，无需 API 密钥。

```powershell
./scripts/start-local.ps1 -NoWeb
Push-Location backend
../.venv/Scripts/python.exe -X utf8 -m pytest tests/test_collection_tasks.py -v --basetemp=../runtime/tmp-$([guid]::NewGuid().ToString("N"))
Pop-Location
```

重点演示 `test_resume_after_pause_timeout_and_crash`。每页两条，第一页提交一条后暂停，恢复后处理第二条。第二页首次请求超时，模拟时钟前进一分钟后重试。第三条提交后模拟旧进程失联，租约过期后新进程处理第四条。最终核对同一个 `run_id` 的四个来源 ID，要求各出现一次。另一个用例 `test_failure_before_commit_reuses_snapshot_on_retry` 在第二条写入后、提交前抛出异常，手动重试只重做第二条。

## 接入与运行

1. 由 1 号合入 [迁移 102_01](../backend/migrations/102_01_collection_tasks.sql)。保留 001～004，使用项目迁移器执行。新表 `collection_job` 保存请求键、适配器和当前页，`collection_command` 保存控制命令。只有新接口创建的任务会被领取。
2. 由 1 号在应用创建时引入 `from .collection_tasks import router as collection_router`，将路由传入 `create_app(collection_router)`。已有其他模块时一起传入，只注册一次。正式接入前请确认来源接口归属、列表范围和 `task_id` 字段，同步 SPEC 并按评审结果生成 OpenAPI。默认快照检查不覆盖临时路由。
3. 由 9 号按 [页面挂载示例](p10-collection-handoff.md) 传入 `collectionTasksApi`。10 号核对按钮、进度轮询与错误展示。11 号在隔离环境复测实际菜单和浏览器链路。

未正式挂载前，可在已运行本地 MySQL 的情况下从仓库根目录进入 `backend`，用以下命令在本机单独运行接口。确保 8000 端口空闲。管理员账号沿用已有登录流程。

```powershell
Set-Location backend
../.venv/Scripts/python.exe -X utf8 -c "import uvicorn; from app.main import create_app; from app.collection_tasks import router; uvicorn.run(create_app(router), host='127.0.0.1', port=8000)"
```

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
| POST | `/collection-tasks/{task_id}/pauses` | RUNNING → PAUSED |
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
- 超时、网络异常、来源 5xx 等可恢复错误分别等待 1、2、4、8 分钟，耗尽后 FAILED。原适配器没有透传限流等待时间，遇 `RATE_LIMITED` 或交互验证时停止自动访问，遵守来源限制。来源失效返回 `SOURCE_DISABLED`。失败详情仅包含脱敏错误码。
- 单行校验失败回滚该行，计入 `failed`，在检查点的 `invalid_rows` 记录从 1 开始的位置。批次处理完毕可显示 SUCCEEDED 和 `RECORD_INVALID`，验收时仍须核对失败数。任务级故障保留最后提交的检查点。
- 回退时先停止收取新任务，再核对运行中的任务、暂停或停止执行器，撤去路由与菜单，保留迁移和历史记录。原命令行导入入口可独立使用。
