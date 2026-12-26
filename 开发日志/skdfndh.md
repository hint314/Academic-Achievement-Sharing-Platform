# 开发日志 · @skdfndh

## 2026-12-20 18:05 ｜ #17 ｜ 二阶段多分片下载与续传

- 3 号负责 FR-01、FR-06 的快照下载环节。共同基线 `8c39576`，分支 `feat/p03-snapshot-v2`，目标 `feat/p11-cloud-bulk`。关联 [#17](https://github.com/hint314/Academic-Achievement-Sharing-Platform/issues/17)。
- 原下载器遇到等长但 CRC 错误的临时文件会反复校验失败。现在 `scripts/fetch_snapshot.py` 将坏片改名为唯一的 `.corrupt` 文件，保留排查证据，下次从头下载该片。ETag 变化时停止该片，核实新清单后另选缓存目录。原单片命令仍可用。
- 新入口 `scripts/fetch_snapshots.py` 读取缓存目录内的 manifest.json，按传入顺序去重。每次运行串行下载，预算统计读取的压缩分段正文，含断流后重试消耗，排除 HTTP 头、网络协议开销和本地缓存。一个缓存目录仅运行一个下载进程。预算不足时保留断点，再次执行时指定新预算。
- 给 4、11 号的交接物是每次运行生成的 `snapshot-report.json`。只从 `files` 读取 part、file、size 和 sha256，交给现有单片入库命令逐片复验。failures 记录错误，pending 记录等待预算的分片，downloaded_bytes 和 retries 是本次总量。没有改动接口、迁移、前端或云端配置。

### 验收记录

在安装项目依赖的 Python 3.11 环境中，从 backend 目录执行。第一条仅使用本地模拟，第二条需要按 README 配置隔离 MySQL。

```sh
python -m pytest --noconftest tests/test_fetch_snapshots.py tests/test_cloud_collect.py::test_snapshot_resume_and_version_guard -k "not mysql_handoff" -q
python -m pytest tests/test_fetch_snapshots.py tests/test_cloud_collect.py tests/test_collection_tasks.py tests/test_quality.py tests/test_quality_import.py tests/test_quality_demo.py -q
```

- 离线 8 项通过。两个 gzip 各 302 字节，分别下载 64 字节后模拟断网，合计重试 10 次，首次累计下载 128 字节。恢复后均从偏移 64 续传。CRC 错误的文件未发布，重跑恢复。版本变化、范围请求被忽略及 412 均被拦截。
- 限额 315 字节时第一片完成，第二片只写 13 字节。下次限额 289 字节，首片复用缓存，第二片从偏移 13 完成。另测响应中断已读 4 字节，17 字节预算仅剩 13 字节可重试。
- MySQL 8.0.45 隔离回归 49 项、10 个子测试通过，另有 Starlette 的 httpx 弃用提示。新增 test_mysql_handoff 将两份下载结果分别交给 cloud_collect.process，写入 2 条成果，并用 FakeClient 逐批复验证据。根目录执行 `python backend/contract.py`，30 条路径、33 个操作一致。
- HTTP 与 OBS 均用模拟服务。未执行真实云端批次，云端复测由 11 号安排。若需回退，停止批量入口，在新缓存目录使用基线的单片命令，保留原目录供核验。

## 2026-12-20 18:17 ｜ #17 ｜ 超长响应计量和模拟清单

3 号在 `203b2f4` 上建立 `fix/p03-budget-report`，补充 #18。下载器将实收正文和剩余预算分开计算。调度报告新增 `overrun_bytes`，表示本轮实际读取的正文超过预算的字节数。4、11 号仍只接收 `files` 中通过校验的文件。

### 异常响应样例

模拟 HTTP 的响应头声明长度超过请求时，下载器在读取正文前拒收。没有长度声明时，服务端可能一次送来超额数据。下面请求 13 字节，首块就收到 20 字节。程序丢弃整段、停止发请求，保留另一片待续。预算限制发送的请求范围，无法撤回已到达的数据。

```json
{
  "max_bytes": 13,
  "files": [],
  "failures": [
    {
      "part": "updated_date=2026-10-08/part_0001.gz",
      "error": "响应超过分段长度",
      "downloaded_bytes": 20,
      "retries": 0
    }
  ],
  "pending": [
    "updated_date=2026-10-08/part_0002.gz"
  ],
  "downloaded_bytes": 20,
  "retries": 0,
  "overrun_bytes": 7
}
```

### 续传完成样例

恢复服务后，对上述两片先给 315 字节，再给 289 字节。以下为第二轮的完整 `snapshot-report.json`，只使用模拟论文。两份文件均重新计算过 SHA-256，首片完全复用缓存。

```json
{
  "max_bytes": 289,
  "files": [
    {
      "part": "updated_date=2026-10-08/part_0001.gz",
      "file": "updated_date=2026-10-08_part_0001.gz",
      "sha256": "092e23d37cead0644aa958a18e887b216cdf34942506dc800d0dabdf1e792cf3",
      "size": 302,
      "downloaded_bytes": 0,
      "retries": 0
    },
    {
      "part": "updated_date=2026-10-08/part_0002.gz",
      "file": "updated_date=2026-10-08_part_0002.gz",
      "sha256": "3c1417f2872a38f4dfb806563d24a6510ba1dad17d1321bb3b2a5f7992f879f4",
      "size": 302,
      "downloaded_bytes": 289,
      "retries": 0
    }
  ],
  "failures": [],
  "pending": [],
  "downloaded_bytes": 289,
  "retries": 0,
  "overrun_bytes": 0
}
```

### 补充验收

在 backend 目录执行 `python -m pytest --noconftest tests/test_fetch_snapshots.py -k overlong_response -q`。旧版少计 7 字节，修复后两种异常响应均正确处理，故障解除后可重跑。按上节两条命令复测，离线 10 项通过，含隔离 MySQL 的回归 51 项和 10 个子测试通过，保留一条 Starlette 弃用提示。接口契约一致。没有访问云端。若需回退此改动，恢复到 `203b2f4`，旧版异常超额统计会偏低。

## 2026-12-23 22:28 ｜ 二阶段集成 ｜ 主线与批量采集合并

- 在 `integration/phase2` 合并 `a03651a` 和 `9e671f8`，合并提交 `877fbae`。解决 README、AGENTS 两处冲突，保留管理员审计与采集两套入口。
- 联调测试改用当前导入器，去掉旧分支导出与路径覆盖。同步正式复核导航、统计快照、样例范围及交接说明。未新增接口、依赖或迁移。
- [复现命令、实测与待验项](../docs/implementation.md#二阶段集成)。后端 179 项及 10 个子测试、显式对账 2 项、Edge 51 项均通过。未连接云端。需要回退时使用合并前的主线版本，保留采集分支和已有数据。

## 2026-12-24 15:01 ｜ 三阶段 03 ｜ 快照进度与两片断点恢复

FR-01～05，分支 `feat/p03-phase3-snapshot`，基线 `5651b2b`。`scripts/fetch_snapshots.py` 在标准错误流显示当前片、偏移、本轮实收、跨片已保存量、预计剩余和重试次数。`scripts/fetch_snapshot.py` 提供分段接收与刷盘通知，区分 ETag 和范围错误。单片命令、文件名、清单及标准输出 JSON 保持原格式。4 号仍从 `snapshot-report.json` 的 files 读取已校验项。

### 复现与实测

从 backend 目录运行，首条仅需本地 HTTP，后两条按 README 配置隔离 MySQL。首条的 `-s` 会打印两轮日志和摘要。

```powershell
../.venv/Scripts/python.exe -X utf8 -m pytest --noconftest tests/test_fetch_snapshots.py::test_local_http_resume -qs
../.venv/Scripts/python.exe -X utf8 -m pytest tests/test_fetch_snapshots.py -q
../.venv/Scripts/python.exe -X utf8 -m pytest tests/test_cloud_collect.py -q
```

用回环 HTTP 服务提供两个 302 B 的模拟 gzip，固定时间戳、64 B 分段。分块延迟 10 ms，测试跳过生产退避等待。第二段每次只发送 4 B 就断开，两片各重试 5 次。预期两片都只保存首段，重启请求均为 `Range: bytes=64-127`、`If-Match: "v1"`。实测请求与预期相同，以下为进度摘录。

```text
[1/2] updated_date=2026-10-08/part_0001.gz 失败 RemoteProtocolError 偏移 64 B | 本次实收 88 B | 已保存 64 B | 预计剩余 540 B | 重试 5
[2/2] updated_date=2026-10-08/part_0002.gz 失败 RemoteProtocolError 偏移 64 B | 本次实收 176 B | 已保存 128 B | 预计剩余 476 B | 重试 10
[1/2] updated_date=2026-10-08/part_0001.gz 续传 偏移 64 B | 本次实收 0 B | 已保存 128 B | 预计剩余 476 B | 重试 0
[1/2] updated_date=2026-10-08/part_0001.gz 校验通过 偏移 302 B | 本次实收 238 B | 已保存 366 B | 预计剩余 238 B | 重试 0
[2/2] updated_date=2026-10-08/part_0002.gz 续传 偏移 64 B | 本次实收 238 B | 已保存 366 B | 预计剩余 238 B | 重试 0
[2/2] updated_date=2026-10-08/part_0002.gz 校验通过 偏移 302 B | 本次实收 476 B | 已保存 604 B | 预计剩余 0 B | 重试 0
```

| 文件 | 续传量 | SHA-256 |
|---|---:|---|
| part_0001.gz | 238 B | `092e23d37cead0644aa958a18e887b216cdf34942506dc800d0dabdf1e792cf3` |
| part_0002.gz | 238 B | `3c1417f2872a38f4dfb806563d24a6510ba1dad17d1321bb3b2a5f7992f879f4` |

两轮共接收 652 B，其中断线重试丢弃 48 B。剩余量按可用缓存估算，旧缓存仍需 ETag 和完整性复验。收到错误 ETag 或 Content-Range 时保留旧断点，拒绝拼接。CRC 错误时隔离损坏片并恢复该片待下载量。异常响应使用 HTTP 替身，存证使用内存替身。未启动云端采集或操作已有任务。

隔离 MySQL 8.0.45 下下载专项 15 项、采集与导入 17 项通过。两次均有同一条 Starlette 弃用提示。根目录运行 `python backend/contract.py`，31 条路径、34 个操作一致。回退时撤销本次提交，沿用原命令和缓存目录，不删除已下载数据。

## 2026-12-24 ｜ 03 独立本地优化 ｜ 采集、成果发现和门户申请

基于 7ce21d6，在独立副本验证。快照单遍校验，截短缓存隔离并重下。FR-25、25a 增加展示申请和线索受理，FR-27～33 补充组合筛选、独立学者检索、摘要高亮和按共同成果计数的合作关系。范围与限制见 [SPEC](../docs/specs.md#成果发现与门户申请)。

隔离 MySQL 8.0.45 全套 192 项与 10 个子测试通过，含快照 21 项及采集导入 17 项。随后增加模拟样本计数并消除 OpenAPI 同名模型冲突，复跑新增集成测试 2 项通过。仅有 Starlette TestClient 依赖弃用警告。旧契约只有成果检索增加可选参数，36 条路径、39 个操作一致。初次类型检查发现未填写的审核意见可能为 undefined，改为空值长度按零计算后类型检查和构建通过。Edge 54 项通过，含移动端检索、双身份受理和摘要纯文本专项。

仅用隔离样例，未测云端性能或覆盖率。迁移 103_01 只新增表。回退时保留迁移文件和已有申请记录。

## 2026-12-24 ｜ 03 ｜ FR-25a 申请受理后的核实与回执

基于 2a0b39e。原先受理后线索离开待审队列，补充待核实、办理记录与学者回执。103_02 增加独立办理表。补录核对已公开成果及署名，归属纠错只调整单项同名误关联，保留原始证据，并写入版本、变更前后值、审计和索引事件。冲突或授权撤回不允许修改公共数据。回退时保留历史迁移、业务记录和已生成的版本。

隔离 MySQL 8.0.45 运行 test_local_extension、test_portal_resolution、test_reviews、test_integration 共 25 项通过，Starlette 提示 TestClient 的 httpx 依赖弃用。Edge 运行 local-extension 与 reviews 共 11 项通过，含双身份补录办结和旧预览失效。类型检查、生产构建、契约校验通过（37 条路径、40 个操作）。纠错写入用后端集成测试验证。未部署、未测云端吞吐量，未经来源核实的线索不自动创建成果。

## 2026-12-24 ｜ 03 ｜ 第四阶段独立开发与验收

本地分支 local/p03-phase4 从 14a536a 开始，包含上轮尚未合入主线的门户核实功能。以主线 2a0b39e 为协作基线，未改动组员分支。集成前应核对 103_02～04、后端入口及 OpenAPI、复核页、检索页与详情页的并行变更。

| 验收目标 | 实施与证据 |
|---|---|
| 领域与辅助关联 | 领域树编辑、别名、历史、防环、版本冲突与主辅领域检索，见 test_catalog.py 与 local-extension.spec.ts |
| 三类非论文 | 取公开专利、科研项目、获奖元数据各 1 条，在隔离许可夹具验证入库、重放、撤权、详情和来源。见 docs/examples/catalog.json |
| 消歧与复核 | 成果按第一小组 SPEC 4.2 的权重评估，学者按 5.1 评分。确认、分别保留、重复决定、自动关联与冲突转人工均用隔离样本验证 |
| 工程质量 | MySQL 8.0.45、Python 3.11.16、coverage 7.18.0。后端共 197 项和 10 个子测试通过，Starlette TestClient 有一项 httpx 弃用提示。Edge 全部 55 项通过。类型检查、生产构建、45 条路径及 50 个操作的接口契约通过 |
| 覆盖率 | 后端 app 目录 3053 行中覆盖 2801 行，四舍五入 92%。清洗 94%、成果消歧 95%、学者消歧 95%、检索 100%、分类 97%、导入 93%、复核 92%。collect.py 为 74%。公开详情过滤内部匹配证据后另跑分类与公开链路 14 项通过 |

### 十万条检索复验

运行 backend/tests/benchmark_catalog.py。隔离库构造十万条模拟论文、千名学者、每项一个来源和一个署名。先预热一次，再按 information、network、learning、model、data 顺序循环四次，每次校验命中两万条、首页十条。P95 取排序第 19 个值。

| 并发 | 请求数 | 中位毫秒 | P95 毫秒 | 最大毫秒 |
|---|---:|---:|---:|---:|
| 1 | 20 | 377.0 | 389.1 | 392.4 |
| 2 | 20 | 253.9 | 352.6 | 408.4 |

两组均低于目标 2000 毫秒。执行顺序与缓存状态不同，不能据此推断双并发更快。复核列表从全量读取后切片改为 MySQL 计数与分页，未单独测量提速比例。

### 开发过程与证据边界

- 需求核对：将初版题名和摘要权重 50% 与 5% 纠正为 45% 与 10%，增加年份差一年的 0.6 分值和强标识冲突检查，规则升级至 catalog-match-v2。
- 实现与审查：复用来源复核事务和版本快照。检查公开响应时发现匹配用 ORCID 与机构映射会跟随 type_details 返回，增加过滤与回归断言。
- 自动测试与修复：首轮浏览器 54 项通过、1 项失败，保存按钮和成功状态被同一个文本定位器命中。改为按角色精确匹配，专项 4 项和全套 55 项均通过。
- 性能分析：拆分隔离样本构造、固定查询、命中数断言与分位数计算。复现入口见 docs/specs.md。
- 上述为 AI 开发与自检记录。人工修改、人工与 AI 的评审对照、独立标注集、CodeArts 构建部署和正式云端压测均需保留实际执行证据，不能用本轮记录替代。

## 2026-12-24 ｜ 03 ｜ 两轮优化与三阶段兼容检查

基线 2a0b39e。合并候选含 14a536a、e78dc21 和兼容调整。保留主线 backend/app/search.py 与 frontend/src/views/SearchView.vue，跨领域入口位于 ScholarFinder，单独通过 FieldSearch 查看结果。默认检索仍按主领域，跨领域条件在路由层并入公开过滤参数，保持重复 field_id 的并集。调整 SPEC 邻接行以消除与 1 号审计文档的冲突。

在临时目录用 git merge-tree 组合候选与 1 号 555a771，隔离运行 test_local_extension、test_portal_resolution、test_catalog、test_audit_summary、test_audit_query、test_achievement_search、test_integration、test_reviews，共 55 项通过，Starlette 提示 httpx 弃用。候选自身 Edge 56 项通过，含详情往返、390px 多领域翻页和主领域回退。类型检查、构建和 45 条路径、50 个操作的契约校验通过。联合检查不含其他成员未推送的工作。

MySQL 8.0.45 先应用主线 7 份迁移，写入旧领域，再应用 103_02～04 至 10 份。旧行 edit_version 为 1，重复迁移通过。开发时各分支使用独立数据库。生产环境需先评估索引创建时间与回退方案，本轮未部署。

## 2026-12-24 ｜ 03 ｜ 统计概览独立优化

以 49e9677 为基线，保留主线检索、公共路由、公开条件、采集和全部既有迁移。概览先按类型、年份、主领域 ID 分组，再关联名称及领域版本。默认路径保留 v2 指纹。可选 v3 仅在隔离测试库验证，见 [复现方法](../docs/specs.md#统计快照隔离实验)。

第一次十万条测试中 MySQL 将批量写入后的来源表估为一行，统计查询运行 92 秒仍未返回。仅限制外层顺序时仍出现相关子查询重复扫描，第二轮在 54 秒时停止该语句。最终使用 JOIN_PREFIX 提示，执行计划显示 achievement_source 与 source_record 均按主键关联。MySQL 8.0.45、128 MiB 缓冲池、单一许可来源、TestClient 单并发。默认路径首次 3096.9 ms，后续 20 次 P95 1933.9 ms。相同数据在独立测试库安装版本校验后首次 1424.2 ms，后续 20 次 P95 12.4 ms。两种模式除生成时间外逐项相同。这是同一提交两种模式的比较，不能据此推断默认配置比旧版更快。

回退只需撤回本次应用改动。独立脚本不进入启动和部署链路，团队库无新增迁移，未对云端进行测试或变更。

## 2026-12-26 ｜ 03 ｜ FR-25、25a 门户申请本地回归

基线 b0457e0。复现旧展示申请被后续操作替代后仍能获批，以及申请人机构缺失时原学者与署名机构冲突仍能办结。修复前两条测试均失败，修复后返回 409，原单仍可驳回，错误纠正不会更新版本或归属。

浏览器复现受理成功后列表请求中断，只提示 Failed to fetch。现保留成功回执，清空失效列表，手动刷新后恢复。模拟办结遇到 409 后旧预览失效，重新核对后才能确认。

隔离 MySQL 执行 test_portal_resolution、test_local_extension、test_claims、test_public_chain、test_reviews，43 项通过。浏览器开启本地采集管理入口，57 项通过。前端构建和接口契约检查通过。未改动检索、迁移或云端服务。

## 2026-12-26 ｜ 03 ｜ 登记消歧、统计快照和管理员写入回归

基于本地门户提交 6a7265d。首次专项测试 10 项失败、7 项通过。修复后原 17 项全部通过。规范化重名在新旧记录两侧都阻断自动追加来源。统计概览排除筛选快照，校验版本、结构和各维度计数。分类管理四个写入口在事务内重新锁定并核对账号与会话。自动关联写入脱敏审计，模拟写入失败时验证来源、成果与候选数据库变更回滚。

隔离 MySQL 执行 python -m pytest tests -q，239 项和 10 个子测试通过，保留 Starlette 的 httpx 弃用警告。前端构建通过，契约一致（45 条路径、50 个操作）。独立工作树没有 .venv，浏览器脚本首次启动报 WinError 2，改用现有解释器在内存中指定子进程路径，Edge 57 项通过。另用内存样例验证快照 14 项、署名匹配 12 项、阈值 4 项。未触碰云端、检索或共享数据库迁移，未在生产规模下压测。

## 2026-12-26 ｜ 03 ｜ A1～A5 登记消歧、门户写入与真实复核回归

基于 main cd368a5，独立本地分支 local/p03-a1-a5。未推送、部署或操作云端。所有数据库验证在本机临时库完成。

- A1 直接通过登记接口导入，无预置学者。修复前第二条同 ORCID 记录没有候选。修复后覆盖首次绑定、转人工、自动匹配、低分保留独立档案及重复编号、校验位错误只留证据。不回填历史数据。
- A2 修复前提交时注销、审核时停用、办结时降级均返回 200。写事务内锁定并复查角色和会话后分别返回 401、401、403。另测编辑时降级不更新版本。独立的成果去重复核模块和采集接口保持原样。
- A3 修复前并发更换说明提交同一 ADD 得到两个 200。修复后只接受一份，另一份返回 409。同键同内容并发重放返回同一申请，不同 NEW 线索可共存。完整回归后额外独立复跑并发场景三次均通过。
- A4 使用真实 Edge、FastAPI 和临时 MySQL，数据为合成夹具。驳回题名修订后公开原题名保留，批准同 DOI 的 DBLP 来源后公开详情包含 OpenAlex 和 DBLP。刷新重查办理结果、版本和理由，每次操作各有一条审计。未拦截该用例的 API。
- 首轮浏览器专项发生连接中断，后续单独复核通过。首次完整回归 57 项通过、1 项失败，原因是两个同名 OpenAlex 链接。将第二条模拟记录改为 DBLP 并核对来源名，未放宽公开链路断言。最终浏览器 58 项通过。工作树沿用已有 Python 环境，仅在运行时把浏览器脚本的解释器路径换成当前解释器，并隔离服务标准输入。前端默认构建、启用采集管理入口构建和 45 条路径、50 个操作的契约检查通过。

### A5 后端行覆盖率

在 backend 目录使用 coverage.py 7.18.0 执行 `python -m coverage run --source=app -m pytest tests -q --tb=short` 和 `python -m coverage report --precision=2`。246 项及 10 个子测试通过，Starlette 的 httpx 弃用警告仍存在。只计本轮常规后端测试，未合并浏览器执行、旧覆盖率或额外复跑。按可执行行加权，共 2958 / 3208 行，92.21%。账号权限、门户认领、成果复核等核心模块超过 80%。采集 collect.py 为 79.73%，命令行 cli.py 未覆盖。零可执行行的初始化文件略去。

| 模块 | 覆盖行 / 可执行行 | 行覆盖率 |
|---|---:|---:|
| audit_query.py | 42 / 42 | 100.00% |
| audit_summary.py | 41 / 47 | 87.23% |
| auth.py | 243 / 254 | 95.67% |
| batch_import.py | 145 / 159 | 91.19% |
| catalog.py | 113 / 117 | 96.58% |
| claims.py | 251 / 263 | 95.44% |
| cli.py | 0 / 39 | 0.00% |
| collect.py | 177 / 222 | 79.73% |
| collection_executor.py | 193 / 229 | 84.28% |
| collection_service.py | 106 / 106 | 100.00% |
| collection_tasks.py | 68 / 68 | 100.00% |
| contracts.py | 158 / 158 | 100.00% |
| db.py | 65 / 72 | 90.28% |
| discovery.py | 53 / 55 | 96.36% |
| identity_review.py | 69 / 71 | 97.18% |
| main.py | 116 / 116 | 100.00% |
| matching.py | 62 / 65 | 95.38% |
| portal_requests.py | 125 / 137 | 91.24% |
| portal_resolution.py | 63 / 68 | 92.65% |
| quality.py | 277 / 295 | 93.90% |
| quality_analysis.py | 55 / 55 | 100.00% |
| quality_reconcile.py | 58 / 60 | 96.67% |
| registry.py | 148 / 159 | 93.08% |
| reviews.py | 234 / 254 | 92.13% |
| search.py | 38 / 38 | 100.00% |
| statistics.py | 58 / 59 | 98.31% |

## 2026-12-26 ｜ 03 ｜ 三项人工修正与回归

基线 e2f0f7f。Codex 定位问题、提示修改方向并在 3f91372 先提交[六项测试](../backend/tests/test_p03_manual.py)，三项异常失败，三个正常对照通过。学生在对话中给出下列具体替换或代码，Codex 代为写入、运行、提交。各步累计通过 4/6、5/6、6/6。可在仓库根目录用 git show 加下表提交号查看原始差异。

| 修正提交 | 修正前可复现现象 | 学生给出的改动 | 验证结果 |
|---|---|---|---|
| caef60f | DOI 10.１２３４/demo 通过校验，规范键列仅支持 ASCII | 把前缀数字的正则字符类从 `\d` 改成 `[0-9]` | 拒绝全角数字，半角 DOI 及链接规范化正常 |
| 9d2a305 | 两边合作者姓名去掉标点后均为空，空值交集使分数从 0.80 升到 0.90 | 两侧分别用带 `if name.strip()` 的集合推导式 | 空白不再贡献分数，案例转为人工复核，正常同名合作者仍为 0.90 |
| 17bcd54 | 快照各项均记 1，V2 公开数量为 2，原判断仍允许复用 | 当 revision 为字典时，若 `revision.get("size") != row.sample_size` 就返回 False | 拒绝错量，正常 V2 与列表型 V3 均可复用 |

额外用隔离 MySQL 和 TestClient 发布两条合成成果，首次查询生成一份 V2 快照。保留版本依据，将快照样本量、总量和各分组计数都改为 1。下一次查询返回 2，快照数增至 2。再次查询仍返回 2，快照数保持 2，验证重算和复用。

在 backend 目录运行 `python -m pytest tests/test_p03_manual.py tests/test_catalog.py tests/test_statistics_v2.py tests/test_statistics_cache.py tests/test_reviews.py tests/test_public_chain.py -q --tb=short`，48 项通过（含上述 6 项），耗时 63.52 秒。Starlette 的 httpx 弃用警告仍存在。契约核对 45 条路径、50 个操作一致。本轮未跑前端或全部后端套件，未使用云端数据。

## 2026-12-26 ｜ 03 ｜ 工程验收与审查记录汇总

[工程验收入口](../docs/p03-acceptance.md)区分 PR #39 全量回归与 PR #40 三次修正。此前基于 e2f0f7f 的 14 项复演耗时 24.93 秒。固定 b0457e0 的五段代码，完成[四轮提示词对照](../docs/p03-review/comparison.md)。[独立练习](../docs/p03-review/exercise.md)、[原始静态答卷](../docs/p03-review/submission.md)与[核验](../docs/p03-review/verification.md)分开留存。历史练习不重复计入修正次数，CodeArts 和真实快照压测仍待补证。

## 2026-12-26 · 3 号本地 P0 与检索验收

[专项记录](../docs/p03-p0.md)对应冻结查询 e11fe8f 和实现 5440798。机构排名按 500 篇原始署名核算。日志写保护与弱匹配仅在隔离库验证。后端 258 项、10 个子测试和 Edge 60 项通过。自动词项预检 186/200，3 号完成 198 项人工盲标，另有 2 个空位，复算 Precision@10 为 196/200（0.980），达到 0.80 目标。验收使用本地独立库，未部署或接入云端。

## 2026-12-26 · 3 号 README 整合

统一[项目首页](../README.md)和[前端指南](../frontend/README.md)的导航，补充界面预览、分角色演示、多副本启动说明和页面源码索引。本地 Edge 检查 980 和 390 像素宽度，图片加载正常，页面及表格无横向溢出。已检查本地链接、章节锚点、路由、PowerShell 语法和接口契约。未启动服务、数据库或采集任务。

## 2026-12-26 · 3 号 README 手机端服务地址

GitHub 首页在 390 像素宽度下的服务表超出可用宽度 18 像素。改为按服务分行列出入口和检查方法，核对保留三个链接、健康状态、数据库地址与库名。

## 2026-12-26 · 3 号检索与增量索引集成

基于 f1162c5 提取检索计数、排序、可选投影与增量修复。保留 7 号主领域和组合筛选，未带入独立第四轮的其他接口与页面。默认迁移不装实验对象，未改批量发布、分片导入、调度、工作流和部署。单篇导入只在实验表存在时同步新增索引。来源许可变化回退实时查询，需停写重建。

- python backend/contract.py 核对 46 条路径、51 个操作。backend 下 python -m pytest tests -q 共 270 项及 10 个子测试通过，含内存对象存储和独立库的采集回归。Starlette 仍提示 TestClient 的 httpx 弃用警告。
- 前端构建通过。使用项目隔离浏览器流程并复用相同版本虚拟环境，Edge 首轮 58 通过、2 项因入口关闭而跳过，设置 VITE_COLLECTION_TASKS=true 后补测通过。
- [本地 50 万条复测](../docs/search-incremental.md)持续写入约 9.06 篇/秒，四并发 72 项 P95 为 1227.64 毫秒。未在云端或共享环境安装索引或压测。正式部署前由部署负责人另核对授权、外键、写入路径与实际负载。

## 2026-12-27 · 3 号百万模拟与批量检索联动

基于 382bcff，核对 4 号多分片导入和 7 号筛选分页。批量发布只在存在实验表时同步新 ID。未改迁移、调度、在线路由、部署和采集入口。公开版[单步检查](../docs/million-preflight.md)需显式配置环境和授权，不附实际交接单。

[模拟结果](../docs/search-incremental.md#百万模拟与批量写入)记录四并发批写期间检索 P95 1766.06 毫秒。留出关键词 P95 2363.75 毫秒，统计失效后重算 18.999 秒，尚未全面达到两秒。原测试副本 62 项后端回归通过。公开版 13 项脚本测试通过，契约 46 条路径、51 个操作一致。未在线上验证、部署或启动采集。
