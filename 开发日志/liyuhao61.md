# 开发日志 · @liyuhao61

## 2026-12-15 20:33 ｜ P04 ｜ 批量导入与对账

- 需求依据为四天并行分工、团队协作规范 v1.2 和第一小组 SRS／SPEC。岗位为 P04，涉及 FR-05～10。分支 `feat/p04-batch-import` 从 `414335f` 开始。
- 新增 `backend/app/batch_import.py`，实现清单校验、单来源 JSONL 离线导入和逐行对账。复用 `collect.import_record` 的来源、版本和复核逻辑，为模拟批次传递 `synthetic` 标记。
- 沿用现有 `ingestion_task` 记录清单、文件摘要、进度和行号。坏行独立回滚，整批故障回滚数据库事务。同一文件重放复用已保存的结果，保留原始引用和复核编号。
- 在 `backend` 运行 `../.venv/Scripts/python.exe -m pytest tests -q`，完整后端套件在临时 MySQL 8.0.46 上通过 74 项。其中跨来源 DOI 测试确认第二条记录进入复核，已发布版本仍保持原样。
- 在空测试库两次运行 `python -m app.batch_import ../docs/examples/manifest.json`。模拟批次 `sample-openalex-001` 来自 OpenAlex 格式的 3 行样例。首次得到新增 1、重复 1、待复核 1、失败 0，原样重放得到重复 3。接口契约 20 条路径、22 个操作一致，Vue 类型检查和生产构建通过。
- Edge 首轮因临时 Vite 服务中断未全部通过。使用新的隔离环境单独复跑后，19 项全部通过。
- 真实联调待测。当前软分文件夹中的批次文件为模拟样例，等 3 号交付带许可依据的真实批次后再跑。
- 交接时请 1 号核对 `collect.py` 的可选参数与原调用方，向 5 号和 11 号提供批次号、行号和统计，向 6 号提供待复核的 `etl_result_id` 和 `source_revision_id`。
