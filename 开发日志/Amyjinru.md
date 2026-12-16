# 开发日志 · @Amyjinru

## 2026-12-16 09:07 ｜ p09 ｜ 成果详情、学者门户和前端集成

- 需求依据为第一小组 FR-24～30、构件 UI 设计 §3.2～3.3 与 [四天分工](../docs/parallel.md)。任务分支为 `feat/p09-detail-portal`，起点为 `main` 的 `e21796f`。使用 Codex 辅助实现和验证。
- 原页面只提供基础展示，检索条件刷新后丢失。现在可以从检索结果查看公开版本、更新时间、来源和引用，按作者进入门户，按四类成果筛选，再返回原检索页。无链接的来源显示文字，同名来源分别展示。非公开记录显示服务端的不可访问提示。
- `ResearchView.vue` 处理详情和门户的路由、错误与重试。`AchievementDetail.vue`、`ScholarProfile.vue` 和 `research.ts` 复用公开接口。链接使用学者编号，授权核对及维护使用门户编号，已有认领、登录和编辑流程不变。
- `App.vue`、`router/index.ts` 和 `style.css` 负责导航、路由和布局。保留 8 号的 `/overview`。7 号交付前由 `DiscoveryView.vue` 承接现有检索，后续可单独替换根路由组件。6 号的复核页面尚未提供。未修改后端、数据库迁移和公共接口。
- 10 号采集任务在默认后端尚未挂载。1 号确认挂载并核对契约后，启动或构建前设置 `VITE_COLLECTION_TASKS=true`，管理员导航才会显示 `/admin/collection-tasks`。取消该变量并重启或重建即可回退，不影响后台任务。
- 当前公开接口未提供学者机构、正式领域标签、来源主次或归属争议功能。研究兴趣取自门户公开字段。新增成果关联、遗漏补报和归属争议仍待接口交付。

### 验证记录

- 前端在 macOS、Node 24.16、Edge 上执行 `npm --prefix frontend run build`，类型检查和生产构建通过。
- 隔离验证使用 Python 3.13、MySQL 9.6 独立实例。仓库的一键浏览器脚本限 Windows，本机复用 `seed_browser_data()` 和独立端口，通过 `create_app(router)` 临时接入采集路由，启用上述开关，执行 `npm --prefix frontend run test:e2e`，23 项全部通过。账号、认领、公开链路对接本地 API，管理员读取任务列表成功，普通用户前端被拒绝、服务端返回 403。七种任务状态和操作使用 10 号模拟用例，未执行真实采集控制命令。
- 新增 `frontend/tests/research.spec.ts`。模拟长标题、长 DOI、同名来源、无效链接、统计失败、404 重试、授权编号不一致、空分类和检索第二页往返。1366px 和 390px 页面无横向溢出。
- 关闭联调开关复测时，运行中的 Vite 热更新为路由模块添加时间戳，10 号模拟用例注入的路由未生效。独立启动默认配置，执行 `npm --prefix frontend run test:e2e -- public-chain.spec.ts research.spec.ts collection-tasks.spec.ts`，13 项通过，1 项真实采集权限测试按条件跳过（已在上述隔离环境通过）。修改路由后建议重启 Vite 再运行注入式测试。
- 真实公开样本使用独立预览库，通过仓库采集器查询 OpenAlex 的 knowledge graph，12 条中 9 条发布、3 条待复核。核对公开论文 W4362579589 的来源链接，点击作者进入门户。未将数据库、原始采集文件或凭据加入 Git。

[桌面详情](p09/detail1366.png) · [手机详情](p09/detail390.png) · [桌面门户](p09/portal1366.png) · [手机门户](p09/portal390.png)
