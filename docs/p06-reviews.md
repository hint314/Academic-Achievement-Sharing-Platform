# 6 号 · 去重与人工复核交接

本模块处理 FR-10～15、FR-34～36 中由导入器明确识别的两类人工裁决：

- `CANDIDATE_DUPLICATE`：新来源用稳定 DOI 命中已有规范成果，核对后才允许把来源并入该成果。
- `SOURCE_CHANGE`：同一来源的新修订改变了已入成果，核对后才允许更新规范字段；驳回不动原版。

同名、相似标题或模糊文本分数不会进入自动合并。该模块不接管缺失分类、非法类型等纯清洗问题，也不实现课程后续阶段的复杂模糊合并。

## 分支与文件

本地分支为 `feat/p06-dedup-review`，基于 2026-12-16 的 `main` 提交 `f9321b4`。本次只增加六号独立文件，没有修改 `main.py`、`contracts.py`、OpenAPI 快照、前端总路由/导航、`api.ts` 或公共样式。

- `backend/migrations/106_01_review_commands.sql`：保存复核命令的幂等回执。
- `backend/app/reviews.py`：独立管理员 `APIRouter`、查询、权限、决定、版本与审计。
- `backend/tests/test_reviews.py`：使用真实隔离 MySQL 和现有批量导入入口构造冲突。
- `frontend/src/reviews.ts`：页面使用的类型与请求函数。
- `frontend/src/views/ReviewQueueView.vue`：独立管理员复核队列与决定页面。
- `frontend/tests/reviews.spec.ts`：拦截 API 的 Edge 浏览器交互测试。

## 1 号接入

在迁移评审后应用 `106_01_review_commands.sql`，并把模块路由交给现有独立应用构建器：

```python
from .reviews import router as reviews_router
from fastapi import APIRouter

app = create_app(reviews_router)
```

路由自带 `/api/admin` 前缀、浏览器写保护和 `ADMIN` 权限检查。接入后由 1 号核对冲突路由、生成并评审契约快照；不要在六号分支手改 `docs/openapi.json`。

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

## 9 号接入

前端在权威菜单接入后，由 9 号在 `frontend/src/router/index.ts` 添加管理员页面，并传入模块客户端：

```ts
import { reviewsApi } from '../reviews'

{
  path: '/admin/reviews',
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

交付时实际结果记录在 `开发日志/p06-待补.md`。真实第三、四数据与 1、7、8、9、11 号的合并后联调尚未发生，不能把模拟客户端测试写成全链路验收。
