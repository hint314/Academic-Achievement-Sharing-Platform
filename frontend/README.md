# 知源 · AASP 前端

[返回项目首页](../README.md) · [完整环境安装](../README.md#本机启动) · [接口契约](../docs/openapi.json) · [浏览器验收](../README.md#验证)

Vue 3、TypeScript 和 Vite 构建页面。[应用外壳](src/App.vue)负责导航，[路由表](src/router/index.ts)控制页面入口，[API 客户端](src/api.ts)向 `/api` 发送请求。

## 本地调试

首次运行请先按[项目首页](../README.md#本机启动)安装依赖并启动完整服务。根目录脚本已经启动前端时，直接访问[成果发现](http://127.0.0.1:5173/)，不需要再开一个 Vite 实例。

**只启动前端**　确认本地后端已启动，进入 `frontend` 目录，在 PowerShell 中运行以下命令。

```powershell
npm.cmd ci
npm.cmd run dev
```

[代理配置](vite.config.ts)默认把 `/api` 转到 `http://127.0.0.1:8000`。使用其他本地端口时，在启动前设置 `AASP_API_TARGET`。管理员采集页面需要设置 `$env:VITE_COLLECTION_TASKS = 'true'` 后重启前端，详见[管理员采集任务](../README.md#管理员采集任务)。

## 按页面找代码

| 页面 | 路由 | 主要文件 |
| :--- | :--- | :--- |
| 成果发现 | `/` | [检索与筛选](src/views/SearchView.vue) · [跨领域检索](src/components/FieldSearch.vue) |
| 成果详情 | `/achievements/:id` | [详情](src/views/AchievementDetail.vue) |
| 学者门户 | `/scholars/:id` | [学者信息](src/views/ScholarProfile.vue) · [合作网络](src/components/ScholarNetwork.vue) |
| 数据概览 | `/overview` | [统计图](src/views/OverviewView.vue) · [机构排名](src/components/InstitutionRanking.vue) |
| 个人中心 | `/account` · `/claims` | [账号](src/views/AccountView.vue) · [认领申请](src/views/ClaimListView.vue) |
| 认领审核与账号管理 | `/admin/claims` · `/admin/accounts` | [认领详情](src/views/ClaimDetailView.vue) · [账号管理](src/views/AdminAccountsView.vue) |
| 成果复核 | `/admin/reviews` | [复核队列](src/views/ReviewQueueView.vue) |
| 采集任务 | `/admin/collection-tasks` | [任务管理](src/views/CollectionTasksView.vue) |

## 提交前检查

在 `frontend` 目录执行 `npm.cmd run build`，同时运行类型检查与生产构建。修改交互后，按[根目录验证流程](../README.md#验证)运行隔离浏览器测试。可在 [tests](tests/) 查找对应页面用例。

- **请求或响应变更**　对照[设计基线](../docs/baseline.md)和[模块 SPEC](../docs/specs.md)，同步接口类型、调用方及异常处理。
- **权限变更**　核对访客、普通用户、已授权学者和管理员可见的操作。服务端仍须逐次校验权限。
- **布局变更**　检查桌面与手机宽度，关注长标题、空结果、加载失败和刷新后的页面状态。
