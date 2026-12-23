# 6 号 · 去重与人工复核交接

本模块处理 FR-10～15、FR-34～36 中由导入器明确识别的两类人工裁决：

- `CANDIDATE_DUPLICATE`：新来源用稳定 DOI 命中已有规范成果，核对后才允许把来源并入该成果。
- `SOURCE_CHANGE`：同一来源的新修订改变了已入成果，核对后才允许更新规范字段；驳回不动原版。

同名、相似标题或模糊文本分数不会进入自动合并。该模块不接管缺失分类、非法类型等纯清洗问题，也不实现课程后续阶段的复杂模糊合并。

## 分支与文件

6 号在 `feat/p06-dedup-review` 交付独立模块，1 号在 `feat/p01-review-integration` 完成后端接入。

- `backend/migrations/106_01_review_commands.sql`：保存复核命令的幂等回执。
- `backend/app/reviews.py`：独立管理员 `APIRouter`、查询、权限、决定、版本与审计。
- `backend/tests/test_reviews.py`：使用真实隔离 MySQL 和现有批量导入入口构造冲突。
- `frontend/src/reviews.ts`：页面使用的类型与请求函数。
- `frontend/src/views/ReviewQueueView.vue`：独立管理员复核队列与决定页面。
- `frontend/tests/reviews.spec.ts`：拦截 API 的 Edge 浏览器交互测试。

## 默认应用与接口契约

项目迁移器应用 `106_01_review_commands.sql`。默认入口 `app.main:app` 和 `create_app()` 均已注册复核路由，测试直接使用默认应用。重复传入 `reviews.router` 会触发路由冲突检查。

[OpenAPI 快照](openapi.json)包含以下三个操作。所有请求需要管理员会话，匿名返回 401，普通账号返回 403。写请求还需要 `X-AASP-Client: web` 和当前会话的 `X-CSRF-Token`。复核说明去除首尾空白后须为 4–1000 个字符。

| 方法与路径 | 用途 | 主要限制 |
| --- | --- | --- |
| `GET /api/admin/reviews` | 分页查看复核队列 | `status`、`kind`、`page`、`page_size`；仅管理员 |
| `GET /api/admin/reviews/{review_id}` | 查看当前成果、提案、阻断原因与结果 | 非本模块问题统一 404；仅管理员 |
| `POST /api/admin/reviews/{review_id}/actions` | 批准或驳回 | 管理员、CSRF、`command_key`、`expected_version` 和复核说明 |

动作请求示例：

```json
{
  "command_key": "review-20261216-001",
  "expected_version": "1",
  "action": "approve",
  "reason": "稳定标识一致，已核对两个来源的题名与年份"
}
```

批准候选重复只给原规范成果追加来源映射，不覆盖原题名；批准来源变更只应用经过校验且未被 `manual_protections` 保护的题名和年份。两者都会递增成果版本、写修订快照与待投递事件。驳回只结束复核并记录理由，不更新成果、来源映射或公开版本。

以下情况禁止批准，但允许管理员在说明理由后驳回：

- 该来源修订已被同来源的更新修订取代。
- 来源已停用或许可未批准。
- 目标成果缺失、已合并或来源已经映射到其他成果。
- 提案中的题名或年份不满足发布规则。

同一管理员用同一 `command_key` 重放同一内容返回原回执；同键改内容、旧版本、已终态后再用新键均返回 409。成果更新、复核状态、命令回执和审计在同一事务提交，审计失败会整体回滚。

## 第二阶段：字段差异与提交确认

管理员详情在原有当前成果、提案和审批限制之外增加 `protected_fields`。它由后端按当前规范成果的 `manual_protections` 计算，页面不自行猜测字段是否受保护。字段示例：

```json
{
  "kind": "SOURCE_CHANGE",
  "current": {"title": "当前题名", "year": 2025},
  "proposed": {"title": "来源更新题名", "year": 2025},
  "protected_fields": ["title"],
  "approvable": true
}
```

页面逐项列出题名和年份的当前值、提案值与判断结果：

- 未变化字段保持普通样式。
- 可应用的变化高亮，并标记“批准后应用”。
- 同时发生提案变化和人工保护的字段使用保护样式，标记“受保护 · 不应用”。
- 候选重复只追加来源映射，页面明确标为“仅核对 · 不写入”，不把来源间题名差异误报为规范成果更新。
- “仅看变化项”只隐藏未变化字段，不会隐藏受保护字段。

批准或驳回分成两步。第一次点击只展开确认区；确认区显示动作、预期版本、复核说明、将应用的字段或受保护字段。取消不发请求。实际确认后才生成命令键并提交；断网重试沿用原命令键。版本冲突返回 409 时关闭确认区、重新读取详情并清除旧命令键，管理员核对最新内容后必须再次确认。

### 契约交接

本分支只改六号负责的后端模块和页面。`GET /api/admin/reviews/{review_id}` 的 `ReviewDetail` 新增必填数组 `protected_fields`；这是唯一契约变化。按团队分工，由 1 号评审后运行 `backend/contract.py --write` 更新 `docs/openapi.json`，六号不手改共享快照。

### 第二阶段验证

- 后端专项覆盖新增字段、保护字段批准结果、驳回保留原版、旧修订阻断、许可撤销、并发重放与回滚。
- 浏览器专项覆盖逐字段状态、仅看变化项、取消不发请求、确认后只提交一次、断网后同键重放、409 后重新确认和 390px 布局。
- 正常路径：来源题名变化得到高亮，确认后提交。异常路径：题名受保护时不覆盖，只应用其他可更新字段，或仅确认来源修订。

## 9 号接入

[管理员路由](../frontend/src/router/index.ts)已接入主导航，使用以下配置。修改时沿用现有注册项。

```ts
import { reviewsApi } from '../reviews'

{
  path: '/admin/reviews', name: 'admin-reviews',
  component: () => import('../views/ReviewQueueView.vue'),
  meta: { requiresAuth: true, adminOnly: true },
  props: { client: reviewsApi },
}
```

页面沿用现有身份状态与公共请求函数，不依赖对 `api.ts` 的改动。普通账号在路由层被阻止，服务端仍独立返回 403。页面在 390px 宽度下改为单列卡片；409 会重新读取详情，写入成功但详情刷新失败时不会误报写入失败。

## 本地验证

在仓库根目录准备隔离 MySQL 后执行：

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m pytest tests/test_reviews.py -q
..\.venv\Scripts\python.exe -m pytest tests -q
Pop-Location

Push-Location frontend
npm.cmd run build
npm.cmd run test:e2e -- tests/reviews.spec.ts
Pop-Location
```

后端测试使用默认应用与临时 MySQL 库。`reviews.spec.ts` 模拟复核决定和冲突响应。另在根目录运行 `.venv/Scripts/python.exe scripts/test-browser.py`，由 `p09-navigation.spec.ts` 通过实际登录和列表接口核对匿名、普通用户、管理员的访问结果。审批写入与回滚由后端用例单独验证。
