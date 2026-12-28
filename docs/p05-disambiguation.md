# 5 号 · 离线重复候选与误判分析

本工具用于 FR-06～15 的离线消歧评估。它读取人工准备的论文对，按归一化题名、作者、年份和 DOI 给出疑似重复候选及理由，统计正确命中、误报和漏报。工具只生成提示，不自动合并成果、不改变清洗状态、不写数据库，也不调用正式采集、导入或复核接口。

## 输入约定

输入是 UTF-8 无 BOM 的 JSONL，每行一对记录。示例见[20 对标注样例](examples/p05-disambiguation-pairs.jsonl)。每对包含 `pair_id`、可选的人工标签 `expected_duplicate`、说明 `note`，以及 `left`、`right` 两条记录。

记录至少提供 `id`。判重可使用：

- `title`：原始题名；输出保留原值。
- `year` 或 `publication_year`：整数年份；缺失时仍可分析，但会产生提示。
- `doi`：支持带 `doi:`、`https://doi.org/` 等前缀；比较时统一小写并去前缀。
- `authors`：姓名、来源作者 ID 或机构列表；也兼容 OpenAlex 风格的 `authorships`。

分析在副本上进行，输入文件逐字节保持不变。输出只复制判重所需的题名、年份、DOI、作者和机构原值，不复制输入中的任意附加字段。

## 运行方式

在仓库根目录准备环境后，从 `backend` 目录运行：

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -X utf8 -m app.quality_disambiguation ..\docs\examples\p05-disambiguation-pairs.jsonl --output ..\runtime\p05-disambiguation
```

输出目录必须尚不存在，防止覆盖旧报告。工具先在临时目录写完，再整体改名为目标目录。

输出文件：

| 文件 | 内容 |
| --- | --- |
| `candidates.jsonl` | 仅疑似重复候选，含置信度、命中理由、限制与双方原值 |
| `all_pairs.jsonl` | 全部输入对及候选/非候选结论，便于核查误报与漏报 |
| `summary.json` | 输入摘要、总数、候选数和标注集评估指标 |
| `report.md` | 20 对结果表、误报/漏报列表及使用边界 |

退出码 `0` 表示分析完成；输入格式错误或输出目录已存在时退出码为 `2`，不留下部分结果。

## 判断规则

比较值只在内存中生成，输出同时保留原始题名、年份、DOI、作者名和机构。

- 题名先复用现有 `quality.normalize_title` 处理 HTML、全半角和空白，再统一大小写、重音、连字符与标点，并把 `&` 与 `and` 视为同义。中文标点和英文标点都作为分词边界。
- 作者姓名去掉重音、空格和标点后比较；来源作者 ID 原样比较。作者只有姓名证据时会明确标记，不能当作稳定身份。
- 两个 DOI 都存在且不同，直接列为 `DOI_CONFLICT`，不输出候选。相同 DOI 是强证据，但若题名完全不同会列为 `DOI_TITLE_CONFLICT`，要求先排查错误 DOI。
- 没有相同 DOI 时，题名需归一化后一致或相似度至少 `0.88`，并至少有作者姓名、作者 ID 或机构等独立佐证。只有题名相同而作者和 DOI 都缺失时列为信息不足，不生成候选。
- 双方都有作者但没有姓名或 ID 交集时列为作者冲突。姓名相同但来源 ID 不同，且双方机构都存在却没有交集时列为同名异人机构冲突。
- 双方年份都存在且相差超过一年时，阻止非 DOI 候选；相差一年标记为可能的发布阶段差异。年份缺失作为警告保留。
- 置信度 `high` 用于相同 DOI，或作者来源 ID、题名和年份同时支持的情况；其他有足够组合证据的候选为 `medium`。置信度不表示可以自动合并。

主要问题码：

| 问题码 | 含义 |
| --- | --- |
| `TITLE_EXACT_NORMALIZED` / `TITLE_NEAR` | 归一化题名一致或近似 |
| `DOI_MATCH` / `DOI_CONFLICT` | DOI 支持或明确冲突 |
| `DOI_TITLE_CONFLICT` | DOI 相同但题名无法对应 |
| `AUTHOR_ID_MATCH` / `AUTHOR_NAME_MATCH` / `INSTITUTION_MATCH` | 作者、机构证据 |
| `AUTHOR_NAME_ONLY` | 只有同名，缺少相同来源 ID |
| `INSTITUTION_CONFLICT` | 同名作者在不同机构 |
| `YEAR_MATCH` / `YEAR_ADJACENT` / `YEAR_GAP` | 年份一致、相邻或冲突 |
| `INSUFFICIENT_EVIDENCE` | 只有题名信号，不能形成候选 |
| `DOI_MISSING_*` / `YEAR_MISSING_*` / `AUTHOR_INFORMATION_MISSING_*` | 缺失信息保留为限制 |

## 固定标注样例的实际结果

固定输入为 20 对合成论文记录，正例 10 对、负例 10 对。它覆盖标点、HTML、全半角、大小写、重音、连字符、`&`/`and`、作者顺序、年份相邻、单侧 DOI、同名机构一致和近似题名；负例包含同名不同作者、同名异人不同机构、不同 DOI、相同 DOI 指向不同题名、年份跨度过大、同作者不同研究、信息不足和泛化题名。

| 对号 | 人工标签 | 工具结论 | 置信度 | 主要依据或阻断原因 |
| --- | --- | --- | --- | --- |
| P01 | 重复 | 候选 | high | 题名归一化、DOI、作者 ID 与机构支持 |
| P02 | 重复 | 候选 | medium | 题名、同名作者、机构；年份相邻、姓名证据 |
| P03 | 重复 | 候选 | medium | 重音和大小写归一化、姓名与机构 |
| P04 | 重复 | 候选 | medium | 连字符归一化、姓名与机构 |
| P05 | 重复 | 候选 | high | 题名、DOI；双方作者缺失作为警告 |
| P06 | 重复 | 候选 | medium | 中文标点、姓名与机构 |
| P07 | 重复 | 候选 | high | DOI 前缀归一化、题名；作者缺失作为警告 |
| P08 | 重复 | 候选 | medium | 题名、作者 ID、年份相邻；单侧缺 DOI |
| P09 | 重复 | 候选 | medium | 同名作者与机构相同；来源 ID 不同，提示仅作人工候选 |
| P10 | 重复 | 候选 | medium | 近似题名、姓名、机构与年份 |
| N01 | 不重复 | 非候选 | not_candidate | `AUTHOR_CONFLICT` |
| N02 | 不重复 | 非候选 | not_candidate | `INSTITUTION_CONFLICT`、`TITLE_DISSIMILAR` |
| N03 | 不重复 | 非候选 | not_candidate | `DOI_CONFLICT` |
| N04 | 不重复 | 非候选 | not_candidate | `DOI_TITLE_CONFLICT`、作者与年份差异 |
| N05 | 不重复 | 非候选 | not_candidate | `YEAR_GAP` |
| N06 | 不重复 | 非候选 | not_candidate | `TITLE_DISSIMILAR` |
| N07 | 不重复 | 非候选 | not_candidate | `INSUFFICIENT_EVIDENCE`、作者缺失 |
| N08 | 不重复 | 非候选 | not_candidate | `TITLE_DISSIMILAR` |
| N09 | 不重复 | 非候选 | not_candidate | `AUTHOR_CONFLICT` |
| N10 | 不重复 | 非候选 | not_candidate | `INSTITUTION_CONFLICT`、仅同名作者 |

固定样本实测：正确命中 10，误报 0，漏报 0，真负 10，精确率 1.0000，召回率 1.0000。误报列表和漏报列表均为空。该数字只证明规则能处理这组固定合成样例，不能推断真实全库的泛化准确率。

## 误判风险与处理

- 当前把“同名不同机构且无相同来源 ID”视为阻断。同名异人因此不会提示；但跨机构调动且两个来源都没有稳定 ID 的真实重复会被漏报，需要人工提高证据等级。
- 只有相同泛化题名，甚至年份也一致，但作者和 DOI 均缺失时不输出候选。这样避免把“Editorial”“Research Notes”等泛化题名批量误报，代价是缺少佐证的真重复可能漏报。
- 不同 DOI 优先视为独立成果；若同一论文在不同平台被错误分配不同 DOI，当前会阻断，需另行调查 DOI 质量。相同 DOI 指向完全不同的题名会报告标识冲突，而不是猜测应保留哪条。
- 题名前缀改写过大的中英文记录可能低于相似度阈值。工具不使用摘要、基金号或全文，不把候选结果写成自动合并结论。

## 归组使用与验证

新版正式匹配规则属于导入和身份复核在线链路；本模块只做离线标注评估，不导入 `matching.py`、不修改正式复核接口，也不新增迁移。可由质量人员把可疑记录对写成本模块输入，再人工据候选表复核。

在 `backend` 目录执行专项测试：

```powershell
..\.venv\Scripts\python.exe -X utf8 -m unittest tests.test_quality_disambiguation -v
```

测试覆盖题名/作者/DOI 归一化、20 对标注样例、DOI 冲突、同名异人机构冲突、信息不足、原输入不变、重复执行逐字节一致、非法输入不产生输出以及输出目录不覆盖。
