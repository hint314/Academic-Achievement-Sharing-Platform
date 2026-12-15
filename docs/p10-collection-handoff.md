# 10 号 · 管理员采集任务接口移交说明

2026-12-15　｜　FR-01～05　｜　[PR #4](https://github.com/hint314/Academic-Achievement-Sharing-Platform/pull/4)

**交付状态**　页面、请求模块和模拟测试已完成。核对基线为 `main@046dd1e` 和前端实现 `5dd2239`。此时后端只提供命令行采集，[OpenAPI 快照](openapi.json)未注册下列任务接口，公共导航也未挂载页面。下面列出前端实际使用的模拟约定，供联调核对。

## 谁接手，交付什么

| 负责人 | 接手工作 | 完成标志 |
| --- | --- | --- |
| 2 号 · 后端任务 | 提供来源、列表、创建、详情和四个控制动作。校验角色、来源许可、版本和重复请求，处理检查点和重试 | 给出实际请求、响应和错误示例，暂停恢复不漏不重 |
| 1 号 · 后端集成 | 与 2 号确定来源接口归属，注册路由，对齐字段和响应模型，按仓库流程更新 SPEC 与 OpenAPI | 运行 `.venv/Scripts/python.exe backend/contract.py`，快照与实际服务一致 |
| 10 号 · 页面 | 根据确认后的返回值调整[请求模块](../frontend/src/collectionTasks.ts)和[管理页](../frontend/src/views/CollectionTasksView.vue)，与 2 号核对实际请求 | 创建、进度、错误和按钮在真实响应下符合预期 |
| 9 号 · 前端集成 | 按下文挂载管理员路由及菜单 | 管理员可以进入，普通用户直接访问也会被拒绝 |
| 11 号 · 测试 | 将真实链路加入隔离回归，保留[模拟用例](../frontend/tests/collection-tasks.spec.ts) | 分别记录模拟、真实联调和未测项，附脱敏证据 |

## 联调前先确认的差异

1. [现行 SPEC](specs.md) 的规划段使用 `id`，[并行开发交接 B](https://github.com/hint314/Academic-Achievement-Sharing-Platform/blob/980853ce9891f328db069dd27cb11a8ee2219975/docs/parallel.md)和页面使用十进制字符串 `task_id`。请 1、2 号统一字段。路径使用任务编号，不能用批次 `run_id` 代替。
2. 两个列表暂按 `{ "items": [...] }` 读取，前端只筛选已返回的数据。请确认是否分页、排序以及来源启用状态。若服务端分页，10 号需接通翻页与筛选，避免只展示第一页。
3. 创建表单沿用 [CLI 采样限制](../backend/app/collect.py)，只提交论文关键词和 1–25 条的采样上限。请确认是否增加成果类型、采集模式或范围。上限不等于实际总量。
4. 目前动作成功后直接用响应中的任务替换原行。请确认是否同一任务编号、是否返回完整 JSON。如只返回受理回执、空响应或新任务编号，须先适配请求模块和详情回查。暂停使用独立的 `PAUSED`，不把 `STOPPED` 当作暂停。

## 接口清单

以下路径已包含 `/api`。前端调用 [api.ts](../frontend/src/api.ts) 时省略此前缀。所有请求复用同源登录会话，写操作发送 JSON、`X-AASP-Client: web` 和当前会话的 `X-CSRF-Token`。后端须独立校验管理员身份和写入权限。

| 方法 | 完整路径 | 前端预期 |
| --- | --- | --- |
| GET | `/api/admin/collection-sources` | 可用来源列表，每项含字符串 `source_id`、`name` |
| GET | `/api/admin/collection-tasks` | 任务列表，空列表返回 `{"items":[]}` |
| POST | `/api/admin/collection-tasks` | 受理返回 202 和任务对象 |
| GET | `/api/admin/collection-tasks/{task_id}` | 返回最新任务详情，含版本和进度 |
| POST | `/api/admin/collection-tasks/{task_id}/pauses` | 仅运行中可暂停 |
| POST | `/api/admin/collection-tasks/{task_id}/resumptions` | 仅已暂停可恢复，从已提交检查点继续 |
| POST | `/api/admin/collection-tasks/{task_id}/stops` | 待执行、运行中、已暂停、重试中可停止，前端二次确认 |
| POST | `/api/admin/collection-tasks/{task_id}/retries` | 仅失败可手动重试 |

### 创建任务

```json
{
  "source_id": "1",
  "request_key": "a491a9eb-b306-4028-8df0-7e726372f178",
  "parameters": { "query": "software engineering", "limit": 10 }
}
```

来源编号取自接口。关键词去除首尾空白且不超过 200 字符。网络失败后原表单重发复用同一 `request_key`，修改表单或成功创建后重新生成。后端需验证同键重放不会创建第二个任务。

### 任务详情示例

```json
{
  "task_id": "42",
  "source_id": "1",
  "run_id": "69afdc80-79cd-42f7-bb63-e6c99b087211",
  "version": "2",
  "status": "PAUSED",
  "processed": 3,
  "total": null,
  "error_code": null,
  "progress": { "published": 1, "unchanged": 1, "review_required": 1, "failed": 0 }
}
```

- 基础展示字段为 `task_id`、`status`、`processed`、`total`、`error_code`。列表建议附 `source_id` 供来源筛选，详情附 `run_id`、字符串 `version` 和 `progress`。
- `processed` 等于已发布、未变更、待复核、失败四个非负计数之和。同批已提交行只计一次。`total` 为 null 时显示已处理条数，为 0 时显示空批次，大于 0 时显示进度条。
- `PENDING`、`RUNNING`、`RETRYING` 每轮完成后约 3 秒再查详情，单条失败不影响其他任务。`PAUSED`、`SUCCEEDED`、`FAILED`、`STOPPED` 不自动轮询。其他管理员创建或更新的任务可用“刷新”重新加载。

### 控制动作示例

针对上面的已暂停任务，向 `/api/admin/collection-tasks/42/resumptions` 发送 POST。

```json
{
  "command_key": "a4fbfe5d-0c44-4838-9fa7-3b726b880b46",
  "expected_version": "2"
}
```

四个动作共用此结构。发送前重新获取详情，如状态已改变、动作不允许或缺少版本，页面放弃写入。每次主动提交生成新的命令键。请求结果不明时先核对最新状态，服务端应校验版本并处理重复命令。

| 情况 | 页面反馈与验收重点 |
| --- | --- |
| 401 / 403 | 分别清除登录身份或隐藏任务与控制入口。后端需拒绝未授权读写 |
| 409 | 动作冲突后重新查询详情，提示核对，不自动重发写请求 |
| 422 | 提示检查来源、关键词和条数 |
| 网络异常或服务故障 | 提示重试。轮询单项失败时保留旧数据，提示任务编号 |
| 任务失败或来源受限 | 即使 HTTP 成功也检查状态及错误码。`TIMEOUT`、`RATE_LIMITED` 有专门提示。错误码只传脱敏标识 |

## 9 号挂载示例

真实接口确认后，在 [router/index.ts](../frontend/src/router/index.ts) 导入 `collectionTasksApi`，将以下对象加入现有 routes。在 [App.vue](../frontend/src/App.vue) 的 ADMIN 导航中增加指向此路径的“采集任务”链接。未传 client 时页面只显示尚未接入提示。

```ts
import { collectionTasksApi } from '../collectionTasks'

const collectionRoute = {
  path: '/admin/collection-tasks',
  name: 'admin-collection-tasks',
  component: () => import('../views/CollectionTasksView.vue'),
  meta: { requiresAuth: true, adminOnly: true },
  props: { client: collectionTasksApi },
}
```

## 验收与回退

- **模拟验收**　在 frontend 启动 `npm.cmd run dev`，另一个终端进入 frontend 执行 `npm.cmd run test:e2e -- collection-tasks.spec.ts`。详见[演示说明与截图](../开发日志/leelyn69211111.md)。测试在浏览器中临时注册路由并拦截所有 API，不能据此判定后端通过。
- **真实联调**　在隔离环境按来源创建任务，核对重复提交、暂停后恢复、停止、失败重试、计数和终态。双窗口验证 409，普通用户验证菜单、直达页面和后端拒绝。记录任务号、版本变化及实际结果，隐藏凭据和内部信息。
- **回退**　入口接入后若出现阻断问题，由 9 号撤回该菜单和路由，保留原 CLI。隐藏入口不会停止后台任务，已受理任务由 2 号核对。当前前端提交没有数据库迁移。
