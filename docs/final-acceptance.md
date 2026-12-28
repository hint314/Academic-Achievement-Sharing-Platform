# 期末验收与复现

合入基线为 [PR #52](https://github.com/hint314/Academic-Achievement-Sharing-Platform/pull/52) 的 653340a。[主线检查](https://github.com/hint314/Academic-Achievement-Sharing-Platform/actions/runs/52256418265)仅包含前端构建和契约校验。后续工作流增加临时数据库、浏览器和报告归档，实际结果按对应提交的 Actions 记录查验。按独立测试库、公开元数据离线导入、正式环境分别验收。

## 业务复演

| 范围 | 复演路径与判据 | 证据 |
|---|---|---|
| FR-01、06、07、24 | 管理员打开成果复核、领域管理与成果导入、手工来源与运行监控。登记 HTTPS 入口和许可依据，待核准来源不能写入。字段映射将输入键转为登记键，重复目标拒绝。频率、限速只记录来源约定，不自动下载。按同一站点分批导入，重放不新增，停用后拒绝新导入，撤销唯一许可后查询和统计同时排除 | [登记与撤权测试](../backend/tests/test_catalog.py)、[浏览器联调](../frontend/tests/local-extension.spec.ts) |
| FR-10～15 | 重复来源关联后，读取成果版本，填写关联对应的复核编号和撤销依据，核对后退回队列。再次提交相同版本必须失败。核对原始来源仍在，复核可重新批准或驳回 | [人工关联](../backend/tests/test_reviews.py)、[自动关联](../backend/tests/test_catalog.py) |
| FR-16～18、33 | 改分类后到历史统计与分类版本查看已保存的口径、分布、编号和样本数。历史读取限管理员。当前统计仍按现行许可计算 | [快照读取](../backend/app/catalog.py)、[当前统计](../backend/app/statistics.py) |
| FR-19～26 | 学者提交线索，管理员受理和核实。用旧版本重放、跨账号访问和重复提交核对保护 | [认领](../backend/tests/test_claims.py)、[归属纠正](../backend/tests/test_portal_resolution.py) |
| FR-27～30 | 在成果发现首次输入关键词，最相关与两种年份排序之间切换，检查深页、空页、撤权和字面摘要高亮。主辅领域与详情共用文本分段，不渲染来源 HTML | [精度](../backend/tests/p03_precision.py)、[组合检索](../frontend/tests/achievement-search.spec.ts) |
| FR-31～33 | 学者合作网络按公开共同成果去重，至少两次才画边，机构与领域按需筛选。概览合著图另用小样本，单次合著仍计入 | [统计口径](p08-cooperation.md)、[学者网络](../backend/tests/test_local_extension.py) |
| FR-34～36 | 管理页核对已成功和失败的任务、超时心跳、审核积压、可选索引队列。未安装索引显示未启用。最早待更新成果的修改时间不等同实际入队时间。5xx 计数只覆盖当前服务进程，重启清零 | [审计权限](../backend/tests/test_p03_p0.py)、[指标查询](../backend/app/registry.py) |

[论文和项目](examples/public-metadata.json)配合[专利与获奖](examples/catalog.json)使用。回归选 arXiv 1706.03762、CORDIS 604102、US6285999B1 和 2024 年诺贝尔物理学奖。来源链接在记录中。仅核对公开书目信息，不下载全文或推断未列示的成员。夹具中的许可仅供隔离测试，不能作为正式授权。

## 检索准确率复验

固定 500 篇、20 条查询，每条取前 10 位，不足按不相关计。年份排序与相关性排序分别用各自的冻结结果和标注文件复算，均为 196/200（98%）。相关性排序实际返回 198 项，按查询和成果 ID 匹配复用原判断 191 项，其中 189 项相关。新出现的 7 项经人工补标均相关，另有 2 个空位。原始标注保存在组内。该结果不能推断全库准确率，也未观察到该指标提升。

## 可重复的工程检查

按 README 安装依赖，测试进程使用独立本地 MySQL 和一次性测试账号。先确认数据目录、回环端口和库名。测试夹具创建临时库，禁止传入共享环境。coverage 只在测试环境使用。仓库根目录运行契约和前端构建，后端命令从 backend 目录执行。

```text
python backend/contract.py
npm --prefix frontend run build
python scripts/test-browser.py
python backend/tests/run_review_e2e.py
```

```text
python -m coverage run --source=app -m pytest tests -q --junitxml=../runtime/tests.xml
python -m coverage json -o ../runtime/coverage.json
python -m pytest tests/p03_precision.py -q -s
```

浏览器全套开启 VITE_COLLECTION_TASKS=true，仅测试页面。精度专项需要 AASP_P03_ARCHIVE 指向 500 条冻结样本，先校验文件摘要。冻结排序结果分别见 p03_results.json 和 p03_ranked.json。原人工判断用 scripts/p03_score.py 复算，新版导出文件另加 --relevance。切勿将旧版本文件直接当作新结果。核准数据以外的对照只报告词项命中率。

## 工程材料与发布条件

1. 规范与评审按 [SPEC](specs.md)、[契约](openapi.json)、[项目上下文](../AGENTS.md) 和上表定位。三个人工修正、四题人工审查和提示词对照见 [工程验收](p03-acceptance.md)。按原记录说明人机分工，平台专项只认实际操作日志。
2. CodeArts 依次核对需求与评审单、代码仓库 SHA、检查与构建记录、测试 XML 与覆盖率、制品摘要、部署单和发布后健康检查。保存任务号、环境、执行人、时间和复核人。健康接口固定版本号不证明制品版本。五类智能体记录需包含生成、续写、解释、单测和调试修复的输入、决策与验证。
3. 11 号在获准窗口以同一发布版本、同一独立数据快照复验 1、2、4、5、10、20 并发，分别记录年份和相关性排序、缓存状态、错误率、P95 及资源峰值。准备备份可恢复点、恢复演练和回退依据。没有正式窗口时只准备材料。
4. 回退候选代码无需删除业务记录或执行降级迁移。保留新增来源、审计和复核版本，恢复原应用前先确认在途人工操作完成。撤销关联属于业务写入，禁止用代码回退替代业务核对。
