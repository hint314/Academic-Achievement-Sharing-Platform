# 开发日志 · @kris2024kris-max

## 二阶段 p08 统计与创新 · FR-31、33

- 从包含一期交付的 main 03da458 建立 kuntingdai/p08-statistics-v2。原 GET /api/statistics 与 /overview 入口保持兼容，无迁移或共享契约变更。
- backend/app/statistics.py 每次按公开条件校验成果 ID、类型、年份、主领域及其名称和版本。UTC 当日最近的 v2 快照校验通过后复用分布，跳过 GROUP BY 与快照写入。generated_at 仍是本次核验时间。仍需扫描公开记录，并发首次请求可能重复写快照。
- OverviewView.vue 下的 SampleRelations.vue 及 sampleRelations.ts 独立演示 4 篇虚构成果、3 家机构、4 位学者。同机构同篇只计一次，无向合作边按不同成果计数。撤销 A 的许可后，样例从 4 项降到 3 项、5 条边降到 3 条，全库统计不变。
- 隔离 MySQL 9.6 执行 python -m pytest -q -s backend/tests/test_statistics_v2.py。验证空库、同量改年、领域改名、许可撤销、复用时无分组查询。单次本地观测空库 11.33 ms、复用 2.67 ms，单领域一万条模拟成果首次 66.09 ms、复用 41.13 ms，撤权后归零。仅比较本版本两种请求，未测云端吞吐量。
- python backend/contract.py 校验 31 条路径、34 个操作。frontend 下 npm run build 通过，预览服务配合 npm run test:e2e -- overview 验证固定响应和交互，本机使用 Chrome 替代默认 Edge，1366 和 390 像素共 6 项通过。
- 交接 1、9 号核对页面与统计，11 号可复测云端耗时。未接入线上关系数据。回退时撤销本次提交，旧逻辑仍可读取 v1 快照。

## FR-06～15、34～36 成果复核真实链路

kuntingdai/review-e2e 基于 8ff8ea9。新增独立造数、临时库运行器和 Playwright 配置及用例，保留原模拟测试。后端 10 项、模拟浏览器 8 项、真实链路 1 项通过。双会话冲突及待审版本变化均返回 409，最终仅两条成功命令及对应审计。运行方法、夹具边界和证据说明见 frontend/review-live/README.md。
