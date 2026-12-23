# 开发日志 · @liyuhao61

## 2026-12-15 20:33 ｜ P04 ｜ 批量导入与对账

- 需求依据为四天并行分工、团队协作规范 v1.2 和第一小组 SRS／SPEC。岗位为 P04，涉及 FR-05～10。分支 `feat/p04-batch-import` 从 `414335f` 开始。
- 新增 `backend/app/batch_import.py`，实现清单校验、单来源 JSONL 离线导入和逐行对账。复用 `collect.import_record` 的来源、版本和复核逻辑，为模拟批次传递 `synthetic` 标记。
- 沿用现有 `ingestion_task` 记录清单、文件摘要、进度和行号。坏行独立回滚，整批故障回滚数据库事务。同一文件重放复用已保存的结果，保留原始引用和复核编号。
- 在 `backend` 运行 `../.venv/Scripts/python.exe -m pytest tests -q`，完整后端套件在临时 MySQL 8.0.46 上通过 74 项。其中跨来源 DOI 测试确认第二条记录进入复核，已发布版本仍保持原样。
- 在空测试库两次运行 `python -m app.batch_import ../docs/examples/manifest.json`。模拟批次 `sample-openalex-001` 来自 OpenAlex 格式的 3 行样例。首次得到新增 1、重复 1、待复核 1、失败 0，原样重放得到重复 3。接口契约 20 条路径、22 个操作一致，Vue 类型检查和生产构建通过。
- Edge 首轮因临时 Vite 服务中断未全部通过。使用新的隔离环境单独复跑后，19 项全部通过。
- 2026-12-16 同步 `origin/main@7cc7d4e`，保留原始证据摘要函数、P04 的离线对账说明和主分支的采集任务字段。合并后通过 76 项后端测试、接口契约检查和前端构建。Edge 通过 22 项，管理员采集菜单用例因测试环境未挂载采集路由而按条件跳过。
- 真实联调待测。当前软分文件夹中的批次文件为模拟样例，等 3 号交付带许可依据的真实批次后再跑。
- 交接时请 1 号核对 `collect.py` 中共用的原始证据摘要函数与原调用方，向 5 号和 11 号提供批次号、行号和统计，向 6 号提供待复核的 `etl_result_id` 和 `source_revision_id`。

## 2026-12-16 14:07 ｜ 二阶段 P02 ｜ 在线采集任务限频与队列调度

- **需求依据**　FR-01～05。连续提交同一来源的任务或翻页时要遵守访问间隔。一个来源等待时，其他来源应能继续执行。
- **任务与分支**　二阶段 2 号，`feat/p02-collection-executor-v2` 从 `origin/main@1fc03e9` 创建。该提交包含分工基线 `3861190`，两版的三个任务文件一致。未查到对应的二阶段 Issue，本次仅在本地提交。
- **本次修改**　原执行器会连续请求同一来源，翻页也没有等待。现在按任务号选取每个来源最早的就绪任务，跳过未到期的定时任务、有效租约和等待中的来源。发出请求前在检查点保存下次允许访问的时间。缓存页可继续入库，等下一页时让出执行器，仍能暂停或停止。
- **涉及文件**　`backend/app/collection_service.py` 负责选择候选、锁定来源和检查访问间隔。`backend/app/collection_executor.py` 负责领取、翻页和限流处理。`backend/tests/test_collection_tasks.py` 使用独立测试库、模拟时钟及固定分页样本验证。
- **影响范围**　沿用 `access_policy.request_interval_seconds`，缺省为 2 秒。超时按原有 1、2、4、8 分钟退避。收到 429 的任务仍需手动重试，后续同来源任务遵守可用的 `Retry-After`。现有适配器未透传该响应头时，按首档退避等待至少 1 分钟。采样上限仍为 25 条，无接口、权限、迁移和离线导入变更。
- **模拟自测**　在 `backend` 运行 `../.venv/Scripts/python.exe -X utf8 -m pytest tests/test_collection_tasks.py -q` 可复验。连续提交两条 OpenAlex 和一条 DBLP，设置 7 秒间隔。实测顺序为 OpenAlex、DBLP、OpenAlex，第二次 OpenAlex 请求在第 7 秒才执行。超时、429、并发领取、暂停、停止及旧租约的迟到响应均有对应断言。
- **本地验证**　MySQL 8.0.46 隔离库，在 `backend` 运行 `../.venv/Scripts/python.exe -X utf8 -m pytest tests -q`，145 项及 10 个子测试全部通过，含 27 项采集任务测试。另用五个独立进程和固定样本模拟重启，第一条提交后退出，第 90 秒从缓存页接管，两条来源记录及修订各出现一次。第二个任务到第 120 秒才开始，符合本场景配置。
- **跨端验证**　在仓库根目录运行 `.venv/Scripts/python.exe -X utf8 backend/contract.py`，31 条路径、34 个操作一致。`npm.cmd --prefix frontend run build` 通过。设置 `$env:VITE_COLLECTION_TASKS='true'` 后运行 `.venv/Scripts/python.exe -X utf8 scripts/test-browser.py`，Edge 39 项通过，含管理员通过本地正式接口创建和停止任务。
- **后续与交接**　10 号沿用 `docs/examples/task.json` 核对状态，翻页等待期间保持 RUNNING。未访问外部来源，云端复测交 11 号。回退时先停执行器，核对未完成任务和来源等待期，再恢复基线代码，保留检查点与历史记录。
