# 5 号 · 论文批次清洗与质量报告

分支 `feat/05`，整合基线 `f3dd845`，规则版本 `paper-quality-v1`。4 号批量导入已随 PR #9 合入主分支。5 号读取同一原始批次及其入库回执，单独生成质量结论，保留双方差异。3 号真实批次尚未联调。

## 运行与复验

在仓库根目录运行以下 PowerShell 命令。清洗和离线测试只用 Python 3.11 标准库。输入、输出放在不同目录，每次选择新的输出目录，保留先前的结果。

```powershell
.venv/Scripts/python.exe scripts/p05_sample.py runtime/p05-demo/input
Set-Location backend
../.venv/Scripts/python.exe -m app.quality ../runtime/p05-demo/input/manifest.json --year 2026 --output ../runtime/p05-demo/first
../.venv/Scripts/python.exe -m unittest discover -s tests -p test_quality.py
Set-Location ..
```

也可直接使用 `../docs/examples/manifest.json`。省略 `--year` 时取运行时 UTC 年份。若整批校验失败，命令退出码为 2，不交付部分报告。若仅有单行异常，命令完成后查看各状态计数。

已经启动本地 MySQL 并配置测试环境时，可以在 `backend` 目录运行以下[联合回归](../backend/tests/test_quality_import.py)。测试自动建销隔离库，实际调用 4 号的 `import_batch`，随后用 5 号的 `run_batch` 读取回执，覆盖首轮和重放。

```powershell
../.venv/Scripts/python.exe -m pytest tests/test_quality_import.py -q
```

手动对账时按[4 号说明](p04-batch-import.md)把**同一份原始模拟批次**导入 `aasp_test_` 开头的隔离库。自造批次含 5 行预期失败，4 号命令会返回 1，仍有完整报告。将 JSON 报告放在 `runtime/p05-demo/import.json`，从仓库根目录运行以下命令。兼容 Windows PowerShell 重定向生成的带 BOM 的 UTF-16 报告。

```powershell
Set-Location backend
../.venv/Scripts/python.exe -m app.quality ../runtime/p05-demo/input/manifest.json --year 2026 --output ../runtime/p05-demo/checked --import-report ../runtime/p05-demo/import.json
Set-Location ..
```

[对账模块](../backend/app/quality_reconcile.py)校验批次号、来源、模拟标记、文件 SHA-256、行数、行号、可用来源 ID 和导入计数。结果写入 `reconciliation.json`。对账比较逐行状态和问题码，无法凭导入回执核验库内每个字段的实际值。

## 模拟验收与差异报告

[造数脚本](../scripts/p05_sample.py)生成 17 行，批次号 `p05-synthetic-001`，SHA-256 为 `0e05b6af30e62d271e2f158021afdd0edbb609bd62a86917e5a27b0312a80b28`。使用 Python 3.11、MySQL 8.0.45 和 4 号原版 `app.batch_import`，首轮与重放使用同一个隔离库。5 号共输出 13 个可解析对象、17 条质量明细。第 11 行缺来源 ID，仍保留拒绝状态的清洗副本。第 12～15 行无法作为记录对象处理，只有明细。

| 执行 | 结果 |
|---|---|
| 5 号两轮清洗 | 通过 4，待复核 3，隔离 5，拒绝 5 |
| 4 号首轮入库 | 发布 6，不变 1，待复核 5，失败 5 |
| 4 号原样重放 | 发布 0，不变 12，待复核 0，失败 5 |

| 首轮结果 | 批内行号 | 说明 |
|---|---|---|
| MATCH | 1、3、11～17 | 9 行符合双方状态对应关系 |
| UNCHANGED | 2 | 同一记录重复出现，按物理行保留 |
| RULE_MAPPING | 4～7 | 4 行的标题、年份、类型问题可以对应，但问题码或处置不同 |
| DIFFERENT | 8、9、10 | 3 行均被导入为 published，重放后仍保留差异 |

**需与 1、4 号核对的三行**

- 第 8 行的日期为 `2024-02-30`，5 号隔离。导入器只校验年份，日期字符串可进入成果详情字段。
- 第 9 行的显式 `source_url` 为 HTTP，5 号隔离。导入器取合法的来源 `id` 作为链接，未采用这条 HTTP 地址。
- 第 10 行含自造的嵌套邮箱字段，5 号剔除并转复核。导入器保留原始证据并返回发布状态。此次对账未检查公开接口是否展示该字段。

上述结果均为模拟数据。公共导入规则尚未改动。建议先确定显式链接与来源 ID 的优先级，以及非法日期、敏感字段的统一处置，再由入口负责人整合。隐私清洗按已列入规则的字段名递归剔除，不能识别任意自由文本里的个人信息。

## 2026-12-18 主分支整合验证

| 检查 | 实际结果 |
|---|---|
| [离线单元测试](../backend/tests/test_quality.py) | 15 项通过。使用 coverage 7.18.0 统计，清洗模块 93%，对账模块 96%，合计 94% |
| 后端目录运行 `python -m pytest tests -q` | 103 项通过，含两项与 4 号的集成测试，另有 10 个子测试通过。Starlette TestClient 提示 httpx 依赖弃用 |
| 根目录运行 `python backend/contract.py` | 契约一致，27 条路径、30 个操作 |
| 前端运行 `npm.cmd run build` | 类型检查和生产构建通过 |
| 仓库三行样例与 17 行自造批次 | 两轮清洗副本、逐行明细、质量汇总分别逐字节一致。对账文件与原始数据摘要相符，行号连续。自造邮箱值未出现在 5 号的四份输出中 |

## 交付目标

5 号在数据处理（ETL）环节读取 3 号交付的原始批次副本，逐行记录字段变化、待处理问题和原始证据位置。4 号仍用原始文件入库，双方按 `batch_id + line` 对账。5 号可以离线运行，无需 MySQL、Web 服务或 4 号的导入结果。

| 设计依据 | 本阶段落实方式 |
|---|---|
| 《系统架构设计说明书》第一小组 §3.1、§4 和 ADR 02，第二小组 ADR-001 | 采集与处理分开，保留原件、清洗值、规则版本和问题清单，允许批次重放 |
| 《其他构件设计说明书》§2 增量更新、§4 统计分析 | 记录文件摘要和规则版本，分开计算原始行、隔离行和入库结果。离线报告不推断规范成果数或发布数 |
| 第一小组 SRS §3.4.2、§3.4.4，SPEC §3、§6.4 | FR-06～09 落实论文清洗与问题定位。FR-16～18 先落实来源分类、层级检查和映射版本 |
| [并行手册](parallel.md)与[设计基线](baseline.md) | 按现有 MySQL 项目和岗位边界交付。保留 [collect.py](../backend/app/collect.py) 入口及原有问题码 |

## 四天任务与验收计划

| 时间 | 开发项 | 完成条件 |
|---|---|---|
| D1 | 在 `backend/app/quality.py` 建立单条清洗函数和批次命令行入口 | 从[模拟清单](examples/manifest.json)读取[三行记录](examples/records.jsonl)，生成清洗副本、逐行明细和报告。原文件摘要不变 |
| D2 | 补齐异常规则和 `backend/tests/test_quality.py`，用 4 号报告对账 | 缺标题、非法年份、缺分类、坏行和多问题记录均可定位。逐行解释差异，重复执行不追加行 |
| D3 | 按[3 号交接说明](collection-03.md)复验真实归档，独立清洗副本 | 核对来源、摘要、总行数和异常明细。给 4 号差异清单，给 11 号可复现步骤和脱敏汇总。未收到真实批次时单列未联调 |
| D4 | 修复阻断问题，补齐本文的实际运行命令和测试记录 | 模拟自测与真实联调分列，记录规则版本、输入依据、结果和未验证项。清洗模块行覆盖率目标至少 80% |

## 批次与输出约定

以下为[清洗模块](../backend/app/quality.py)的本地文件约定。

- 输入为单来源论文清单及同目录 UTF-8 无 BOM 的 JSONL。检查批次号、来源、成果类型、带时区的获取时间、许可说明、模拟标志和行数。清单提供 SHA-256 时复核摘要。来源或模拟标志混用、行数或摘要不符时整批报错，避免产出看似完整的报告。
- 原文件从 1 开始按物理行编号，重复 ID、空行和坏行均占行号。坏行单独拒绝，后续记录继续。真实数据保留 `snapshot.part` 和 `snapshot.line` 作为上游引用，对账使用批内行号。
- 用 `--output` 指定 Git 忽略的 `runtime/` 下的新目录，模拟与真实批次分开放置。原文通过文件摘要和行号回查。固定输入、规则版本和校验基准年，重跑须得到相同的清洗值、问题码和计数。

| 输出 | 内容 |
|---|---|
| `cleaned.jsonl` | 每个可解析的记录对象对应一行，含批次、原行号、质量状态、清洗字段和分类依据。待复核或隔离的数据只供内部核对 |
| `issues.jsonl` | 每个输入行对应一行，含 `batch_id`、`line`、可用的 `external_id`、`status`、`issues` 和变更字段名。通过行的问题列表为空 |
| `quality-report.json` | 来源、批次、模拟标志、文件摘要、规则版本、校验基准年、总行数、各状态行数及各问题码涉及的行数 |
| `reconciliation.json` | 仅提供 4 号报告时生成，保留双方状态、问题码、对账分类、导入运行编号与汇总 |

每行只计一个状态，优先级为拒绝（REJECTED）、隔离（ISOLATED）、待复核（REVIEW_REQUIRED）、通过（PASSED）。四项之和等于清单行数。一行可记多个问题，按问题码汇总时同一行同一码只计一次。

## 清洗规则与对账差异

| 字段 | 离线规则与预期处理 | 现有导入行为或交接注意点 |
|---|---|---|
| 标题 | 剥离 HTML 标签，做 NFC 规范化、全半角统一及空白压缩，保留展示大小写。清洗后为空记 `TITLE_MISSING`，非空但长度超出 2～500 记 `TITLE_INVALID`，均隔离 | 导入只去首尾空白，空标题和长度不符均记 `TITLE_INVALID` 并待复核 |
| 年份与日期 | 接受年、年月、年月日精度，不虚构月日。年份范围为 1900 至校验年加 1，含边界。缺失保留空值，非法日期、年份越界或二者矛盾记 `DATE_INVALID` 并隔离 | 导入允许年份为空，越界记 `YEAR_INVALID`。3 号的采样筛选更严，异常用例需另造 |
| 类型与 DOI | 沿用导入认可的论文类型，保留原类型，统一映射为 `paper`。未知类型记 `TYPE_UNKNOWN` 并待复核。DOI 去前缀并转小写 | 导入未知类型记 `TYPE_REVIEW_REQUIRED`。相同 DOI 的合并裁决交 6 号 |
| 分类 | OpenAlex 保留 `primary_topic` 及可用上级，沿用 `OA:` 编码和 `openalex-import-v1` 版本。缺主题标识、层级成环或映射不可靠时记 `CLASSIFICATION_REQUIRED` 并待复核，不猜填“其他” | 对齐 `field_for_work`。仅有有效主题的模拟样本可通过。DBLP 沿用 `DBLP:CS` 和 `dblp-source-scope-v1` |
| 来源与隐私 | 缺失或无效的来源标识记 `INVALID_SOURCE_ID` 并拒绝。链接缺省时可用合法来源 ID 链接，非法链接记 `URL_INVALID` 并隔离。敏感字段剔除，记 `SENSITIVE_FIELD` 并待复核，输出及日志不回显原值 | 4 号使用 `INVALID_SOURCE_ID` 标记无效标识。链接、隐私等额外检查单列差异 |
| 行格式 | 解码或 JSON 解析失败记 `INVALID_JSON`，非对象记 `RECORD_NOT_OBJECT`，均拒绝 | 按 4 号分支 `92be67b` 的行号及原因码核对，联调时复查实际版本 |

## 最小验收样例

| 模拟批次行号 | 5 号预期 | 4 号空库首轮预期 | 核对理由 |
|---|---|---|---|
| 1 | PASSED | published | 题名、年份、主题有效 |
| 2 | PASSED | unchanged | 与第 1 行完全相同，清洗保留两行，导入只新增一次 |
| 3 | REVIEW_REQUIRED | review_required | 缺少主分类，问题码为 `CLASSIFICATION_REQUIRED` |

另用独立样本覆盖 1、2、500、501 字符标题，1900 前后和跨年边界，非法闰日，空年份，分类缺失或成环，敏感字段，坏行后接正常行，以及同一行同时缺标题和分类。重放时，5 号仍应得到两行通过、一行待复核，4 号可全部返回 `unchanged`。参见[现有导入测试](../backend/tests/test_public_chain.py)。

## 联调边界

- 交 1、4 号核对标题、日期和类型的问题码对应关系及处置差异。保留离线判定和实际导入结果两列。共享校验、数据库和公开行为的调整由相关负责人确认。
- 5 号本轮不接管采集、入库、人工合并或发布。领域树管理、全量历史版本复算、其他成果类型与管理员质量统计接口留作后续需求，详见[模块 SPEC](specs.md)。
- 离线测试可用标准库 `unittest` 单独运行。仓库默认 pytest 会加载 [MySQL 自动夹具](../backend/tests/conftest.py)，完整后端回归单独记录。
