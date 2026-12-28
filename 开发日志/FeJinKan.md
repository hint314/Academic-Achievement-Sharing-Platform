# 开发日志 · FeJinKan

## 2026-12-22 22:20 ｜ 二阶段 P06 成果复核 ｜ 字段差异与提交确认

- 需求依据：二阶段 6 号“成果复核”分工；六号负责 `backend/app/reviews.py`、`ReviewQueueView.vue`、复核专用请求和用例。
- 四天协作：二阶段共同基线 `3861190`；本地分支 `feat/p06-review-diff-v2`。正常、冲突和保护字段均使用隔离 MySQL 与模拟复核客户端。1 号负责评审并生成契约快照，9 号继续维护正式路由、菜单与公共样式。
- 任务与分支：GitHub 尚未执行 Issue、推送、PR 或合并；本地基于 `3861190` 新建 `feat/p06-review-diff-v2`。
- 本次修改：详情响应返回当前成果的 `protected_fields`；页面逐字段显示当前值、提案值与变化状态，增加“仅看变化项”和批准/驳回二次确认。保护字段明确标出“不应用”；候选重复明确只追加来源。取消不发请求，断网重试沿用命令键，409 后刷新并重新确认。
- 涉及文件：`backend/app/reviews.py`、`backend/tests/test_reviews.py`、`frontend/src/reviews.ts`、`frontend/src/views/ReviewQueueView.vue`、`frontend/tests/reviews.spec.ts`、`docs/p06-reviews.md`。
- 影响范围：`GET /api/admin/reviews/{review_id}` 的 `ReviewDetail` 新增必填 `protected_fields: string[]`；其余接口、权限、数据表与公共入口不变。契约检查当前只差这一字段，由 1 号评审后生成快照。
- 验证结果：后端复核专项 10 项通过；后端全量 125 项、10 个子测试通过；前端类型检查与生产构建通过；复核浏览器专项 7 项通过；相关前端回归 27 项通过、1 项按原设计跳过；已检查桌面与 390px 复核确认截图。
- 后续与交接：由 1 号确认新增响应字段并更新 OpenAPI；由 9 号在正式联调时核对管理员入口；本分支未推送或修改 GitHub 网站内容。

## 2026-12-28 12:50 ｜ 三阶段 P05 清洗与消歧 ｜ 离线重复候选与误判分析

- 需求依据：三阶段 5 号 FR-06～15，新增归一化题名、作者和年份候选提示，使用至少 20 对人工标注样例评估正确命中、误报与漏报，不自动合并。
- 四天协作：从 `5651b2b` 建本地分支 `feat/p05-phase3-disambiguation`，并按组长要求同步 `main` 的 `f92a24d`。只使用合成标注样例，不依赖云端、数据库或正式复核接口。
- 任务与分支：本地分支 `feat/p05-phase3-disambiguation`；未创建 Issue、未推送、未提 PR、未修改 GitHub。
- 本次修改：新增标准库离线候选分析器；处理 HTML、全半角、重音、大小写、标点和 `&`/`and` 归一化；组合 DOI、题名相似度、作者 ID/姓名、机构和年份给出候选；输出原值、理由、冲突与信息缺失解释，并统计标注集指标。
- 涉及文件：`backend/app/quality_disambiguation.py`、`backend/tests/test_quality_disambiguation.py`、`docs/examples/p05-disambiguation-pairs.jsonl`、`docs/p05-disambiguation.md`、本日志。
- 影响范围：仅新增离线命令和文件输出，不新增路由、迁移或依赖；不改 `quality.py`、正式 `matching.py`、身份复核、数据库或公开接口。
- 验证结果：20 对样例正反各 10，对固定集正确命中 10、误报 0、漏报 0、真负 10；质量专项 29 项通过；后端全量 284 项及 14 个子测试通过；契约 46 条路径、51 个操作一致；前端类型检查和构建通过。
- 后续与交接：固定合成集的 1.0 指标不代表真实全库泛化准确率；同名异人无来源 ID、泛化题名缺佐证和跨平台不同 DOI 的保守阻断已在文档中列为已知限制。由后续真实标注集继续评估，不接入自动合并。
