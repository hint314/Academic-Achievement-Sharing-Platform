# 开发日志 · @pxr

## 2026-12-15 18:09 ｜ p02 ｜ 采集任务与执行器

- 需求依据为 FR-01～05，按四天并行分工和 [10 号移交说明](../docs/p10-collection-handoff.md) 提供来源、列表、创建、详情、暂停、恢复、停止和重试。具体路径和返回样例见 [2 号接入说明](../docs/p02-collection-tasks.md)。
- 从 `main@e8ec03f` 创建 `feat/p02-collection-tasks`。使用岗位编号 p02，GitHub Issue 待关联。
- 在 `backend/app/collection_tasks.py` 和 `collection_service.py` 实现仅管理员可访问的接口、请求重放、版本校验和操作记录。复用已有登录、CSRF 校验与来源适配器。新增 `102_01_collection_tasks.sql` 保存后台任务页和控制指令，不修改原迁移。
- 在 `backend/app/collection_executor.py` 实现独立执行器。领取任务后在事务外获取样本，逐条调用 `import_record`，同一事务内更新检查点和计数。恢复时沿用批次，拒绝过期执行器写入。原 CLI 保持独立。

### 隔离验证

环境为 Windows、Python 3.14、MySQL 8.0.45、Node 24.14.1、Edge。首次运行遇到系统 pytest 临时目录权限问题，改用每次新建的 `runtime/tmp-<随机编号>`，未调整系统权限。

| 检查 | 实测结果 |
|---|---|
| 原 001～004 数据库追加迁移，随后再次执行迁移 | 通过。pytest 临时空库也可完整初始化 |
| 在 backend 执行 `../.venv/Scripts/python.exe -X utf8 -m pytest tests -q`，附独立临时目录参数 | 原有 49 项和新增 14 项全部通过。Starlette 提示 TestClient 使用 httpx 的兼容性警告 |
| `tests/test_collection_tasks.py` 固定两页各两条，暂停恢复、第二页超时、旧租约失效 | 4 条来源 ID 各出现一次。同一批次无遗漏、无重复。提交前故障重试仅重做未提交行 |
| 并发重放和权限 | 同键并发只生成一个任务。两个执行器仅一个领取成功。两个管理员用相同版本操作分别返回 200、409。未登录、越权、CSRF 错误均被拒绝 |
| 根目录 `.venv/Scripts/python.exe -X utf8 backend/contract.py` | 默认 20 条路径、22 个操作与快照一致。新增 8 个操作由独立挂载测试核对 |
| 根目录 `.venv/Scripts/python.exe -X utf8 scripts/test-browser.py` | 19 项通过，包含 10 号的模拟响应测试。安装时部分 npm 依赖提示当前 Node 小版本偏低 |
| 本机临时挂载 10 号原页面和 2 号 FastAPI，使用 Edge、隔离 MySQL 与固定来源 | 页面创建后处理 1/3，暂停并恢复至发布 3/3。限流后显示错误，手动重试并确认停止通过。浏览器直连后端，仅替换外部来源。未改共享入口 |

### 真实来源联调

2026-12-15 在隔离库分别匿名检索 `software engineering`，每个来源上限 1 条，未取得真实记录。任务结束后清理临时库，未连续重试。

| 来源 | 批次 run_id | 实得 | 结果 |
|---|---|---:|---|
| OpenAlex | `700f3601-644c-41c9-9407-88b7f05ef464` | 0 | FAILED，RATE_LIMITED，等待可用额度 |
| DBLP | `b45a0798-06ac-4788-a4ca-62ac55ae7518` | 0 | FAILED，当次为 IMPORT_FAILED，具体原因未确认。随后细分来源验证及非 JSON 错误码，验证提示分支已用模拟样本复测 |

### 后续与交接

1 号确认 `task_id`、来源列表归属、列表分页方案，接入路由和迁移，评审后同步 SPEC 和 OpenAPI。9 号挂载入口，10 号检查正式页面。2 号在来源允许访问后补测真实采样和进度，11 号复验正式集成。当前仅验证小批采样和固定分页样本，真实来源成功入库及正式导航仍待验证。
