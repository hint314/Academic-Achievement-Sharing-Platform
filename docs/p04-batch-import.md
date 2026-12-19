# 4 号批量导入与对账

FR-05～10。接收 3 号的论文数据，使用现有 `collect.import_record` 写入 MySQL。对账报告交给 5 号和 11 号，待复核条目可凭 `etl_result_id` 和 `source_revision_id` 交给 6 号。

单条导入沿用 `synthetic` 参数，默认值为 `False`。批量模块与单条导入共用 `raw_evidence` 计算原始证据摘要，集成时请 1 号核对这处共享改动。

## 批次输入

- 每批来自 OpenAlex 或 DBLP 的一个来源，成果类型为 `paper`。DBLP 使用现有适配器的字段格式，并可通过 `_raw_record` 保留原始证据。
- [清单](examples/manifest.json)包含 `batch_id`、`source`、`achievement_type`、`acquired_at`、`count`、`license_basis`、`synthetic` 和同目录的 JSONL 文件名 `file`。获取时间使用带时区的 ISO 8601 时间。导入沿用数据库里的来源启用和许可状态。
- [JSONL](examples/records.jsonl)使用无 BOM 的 UTF-8 编码，每行一个对象，`id` 为稳定来源链接。`count` 是物理行数，包含重复项和坏行。模拟批次的记录都标记 `synthetic: true`，并使用 `aasp_test_` 开头的隔离库。真实批次和模拟批次分别存放。
- 入库前按原始文件字节计算 SHA-256。清单可省略 `sha256`，提供时必须与计算结果的小写十六进制字符串一致。摘要为空、不符或 JSONL 带 BOM 时拒绝整批，不创建任务。
- 收到 3 号的归档后，按[采集交接说明](collection-03.md#接收文件)先复验，再按 `index.json` 中的顺序导入各批次。

## 导入并保存报告

先按项目 README 准备 MySQL 和后端依赖，将 `DATABASE_URL` 指向已迁移的目标库。在仓库根目录的 PowerShell 运行，将清单路径替换为收到的文件。

```powershell
Set-Location backend
New-Item -ItemType Directory -Path '..\runtime' -Force | Out-Null
..\.venv\Scripts\python.exe -m app.batch_import 'D:\data\manifest.json' > '..\runtime\batch-report.json'
```

标准输出为 JSON。`progress` 分列新增发布 `published`、重复或原样重放 `unchanged`、待复核 `review_required` 和失败 `failed`。`rows` 保留从 1 开始的原始行号、结果及原因码，已入库的行附原始文件引用和可用的来源修订编号。数据库在 `ingestion_task` 同时记录清单、文件 SHA-256、统计和逐行对账。真实文件与报告放在被 Git 忽略的 `runtime/` 或团队约定的本地目录。

退出码 `0` 表示批次处理完成且没有失败行。`1` 表示批次已提交，报告中有已隔离的失败行。`2` 表示清单无效、来源或模拟标记混用、或遇到整批错误，数据库事务回滚。已保存的原始证据按内容摘要命名，可以保留以供追溯。

## 本地验收

启动本地 MySQL 后，从仓库根目录运行下列命令。测试会自动创建并删除隔离数据库。

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m pytest tests/test_batch_import.py -q
```

空库首次导入三行样例应得到 `published=1`、`unchanged=1`、`review_required=1`、`failed=0`。原样重放三行都计为 `unchanged`，成果与来源修订数量不增加，之前的待复核记录仍可查。用例另覆盖坏行隔离、整批校验、并发重放、故障回滚及 DBLP 原始证据。不同来源的论文 DOI 相同时，验证后一条进入复核并保留已发布版本。
