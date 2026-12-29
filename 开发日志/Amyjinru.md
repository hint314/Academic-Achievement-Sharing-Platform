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

## 2026-12-23 09:02 ｜ p09 二阶段 ｜ 成果复核入口与门户返回

- 从 `3861190` 建立 `feat/p09-review-portal-v2`。依据 FR-10～15、24～30、34～36 和 [6 号复核交接](../docs/p06-reviews.md)实施。使用 Codex 辅助开发和验证。
- 基线复现：管理员导航没有成果复核。带 `q=graph&year=2023&achievement_type=paper` 访问详情，点作者进入门户，再点顶部「成果发现」，地址退回根路径，筛选消失。
- `App.vue` 和 `router/index.ts` 新增管理员菜单「成果复核」及 `/admin/reviews`，复用身份校验并向已有队列传入 `reviewsApi`。入口独立于采集开关。未修改 6 号组件、7 号检索、后端和契约。
- `research.ts` 仅传递检索支持的参数，保留重复的 `field_id`。详情、门户与主导航复用同一规则。`from` 表示前一页的成果或学者编号，`portal_type` 记录门户内分类，两者不进入检索请求。移动端保留返回入口，点「查看来源」可聚焦来源列表，通过域名和路径区分同名记录。缺少有效 HTTPS 链接时保留来源和获取时间。
- 联调与回退：原后端需包含 `GET /api/admin/reviews` 及已有详情和决定接口。若入口阻断联调，先撤回新增菜单和路由及其导入，保留队列模块和后端。11 号按候选版本复测云端，本次只使用本机服务。

### 复现与证据

类型检查与生产构建通过。开启采集入口，在隔离库运行完整浏览器回归，41 项通过。关闭采集入口，复测导航、公开链路及门户，11 项通过，1 项采集专项按条件跳过。两组有重叠，不累计计算。Edge 测试使用本机直连，未修改共享测试配置。

1. 仓库根目录运行 `npm --prefix frontend run build`。运行本机前后端后，执行 `npm --prefix frontend run test:e2e -- p09-navigation.spec.ts`。模拟用例复用正式路由，覆盖匿名、普通用户、学者、管理员，以及 390px 下双领域、类型、年份、开放状态、排序和第 2 页往返。用例验证刷新后仍能返回门户原分类，并检查同名、缺失和无效来源链接。
2. 实际登录用例需要隔离测试账号。Windows 可在本地测试库启动后设置 `$env:VITE_COLLECTION_TASKS='true'` 并运行 `.venv/Scripts/python.exe scripts/test-browser.py`。未提供隔离账号时会跳过登录用例。macOS 本地使用 Python 3.13、MySQL 9.6、Edge，在新测试库执行迁移并调用 `seed_browser_data()`。对夹具中同一来源编号追加一次模拟题名修订，产生一条待复核记录。通过默认 FastAPI 应用和 Vite 在独立端口运行 Playwright。
3. 本地实际请求未注入复核路由、未拦截复核接口。匿名直达转登录，接口返回 401。普通用户登录返回无权限页，接口返回 403。管理员从主导航进入，列表返回 200 并显示待复核记录。复核决定及冲突的浏览器用例使用模拟响应。后端在独立测试库运行 `python -m pytest tests/test_reviews.py -q`，10 项通过。
4. 公开样本使用本地预览库的 OpenAlex 记录 W4362579589。以 graph、论文、2023、开放获取、年份从旧到新检索。1366px 和 390px 下核对来源、点击作者、返回详情及顶部导航回到检索，原筛选全部保留。仅验证模拟视口，未做真机或云端测试。
5. 在临时目录将本轮入口与 `main` 的 `1fc03e9` 及 6 号 `d1042bd` 的复核模块试接。首次测试端口占用，切换空闲端口后 `p09-navigation.spec.ts` 和 `reviews.spec.ts` 共 13 项通过。其他岗位代码未纳入本分支。

[复核队列](p09-v2/p09-reviews.png) · [普通用户受限](p09-v2/p09-forbidden.png) · [模拟多来源](p09-v2/p09-sources.png)

[桌面详情](p09-v2/p09-detail-1366.png) · [手机详情](p09-v2/p09-detail-390.png) · [学者门户](p09-v2/p09-scholar-390.png) · [返回检索](p09-v2/p09-return-390.png)

## 2026-12-28 ｜ p09 ｜ 第三阶段主领域检索

分支 `feat/p09-phase3-fields` 从最新拉取的 `origin/main`（`f92a24d`）创建。功能和测试提交为 `fbd9076`，对应 FR-16～18、FR-27～30。使用 Codex 辅助实现和验证。

`frontend/src/views/SearchView.vue` 继续从统计结果 `by_field` 取值。`frontend/src/components/FieldPicker.vue` 按名称过滤，按编号区分同名项，已选项可逐项移除。分享链接示例为 `/?field_id=4099&field_id=4100`，检索请求同样重复传参。未修改主辅领域检索、公共路由、接口或数据库。

### 验收与复现

- 在仓库根目录运行 `npm --prefix frontend run build`，类型检查和构建通过。`.venv/bin/python backend/contract.py` 校验通过，46 条路径、51 个操作。
- 启动 `npm --prefix frontend run dev -- --port 5199`，在另一终端运行 `AASP_QA_OUTPUT="$PWD/runtime/p09-shots" AASP_E2E_BASE_URL=http://127.0.0.1:5199 npm --prefix frontend run test:e2e -- achievement-search.spec.ts`。Edge 专项 8/8 通过。
- 模拟范围为统计、检索、详情和匿名身份响应。`frontend/tests/achievement-search.spec.ts` 本地生成 4,100 个领域。旧版实测 4,101 个选项节点，扣除“全部领域”后为 4,100 项。新版收起时没有候选框，首次展开 50 项，点击查看更多后 100 项。仅减少页面渲染数量，统计接口仍传输完整列表。
- 输入“人工智能”匹配一条长名称及两条同名记录，模拟输入法选词事件不会误选。回车切换首项，方向键、Tab 和空格可选其他项。无匹配时保留已选标签，刷新、翻页、进详情再后退都保留多选。清空后恢复默认。统计返回 503 时仍可按编号回显和移除。
- 本机 macOS、Edge 模拟视口截图见 [390px](p09-phase3/fields-390.png)、[768px](p09-phase3/fields-768.png)、[1366px](p09-phase3/fields-1366.png)。三个宽度均无页面横向溢出。未做真机、系统输入法或云端验收。
- 本地联调用隔离 MySQL 和默认 FastAPI 应用，未拦截请求。390px 下选中测试库唯一领域 Fixture topic，检索请求携带 `field_id=1` 并返回 200，打开详情后浏览器后退仍显示该名称。
- 隔离 MySQL 下在 `backend` 运行 `../.venv/bin/python -m pytest tests/test_local_extension.py tests/test_portal_resolution.py tests/test_achievement_search.py tests/test_catalog.py tests/test_reviews.py -q`，43 项通过，有一条测试客户端依赖弃用警告。
- 完整浏览器回归在仓库根目录启动。仓库的 `scripts/test-browser.py` 限 Windows，macOS 临时适配了进程启动与清理，沿用迁移、`seed_browser_data()`、独立端口和 Edge，设置 `VITE_COLLECTION_TASKS=true`，66/66 通过。完整回归启动时包含原有 5 项检索测试。新增 3 个宽度的场景及键盘处理改进后，单独复跑上述检索专项 8 项，两个结果有重叠。

回退时执行 `git revert fbd9076`，复测旧的多领域链接、翻页及清空，无需数据迁移。

## 2026-12-29 ｜ ECS 自动部署

- 工程任务基于 `1d3903d`，分支 `ops/main-cd`。将 ECS 已安装的控制脚本、构建脚本和 systemd 单元纳入 `deploy/`，补充测试和运维说明。未改动前后端、CI 和数据库。
- 本地运行 `python3 -B -m unittest discover -s deploy -v` 和 `bash -n deploy/build.sh`。10 项测试通过，脚本语法检查通过。4 个控制文件的 SHA-256 与安装版本一致。
- ECS 已对 `dbedd1f` 完成隔离构建预演，首页与当时线上版本一致。定时器首次运行跳过同版本。新提交的实际切换待本次 PR 合并后核验，失败回滚只做了模拟测试。

## 2026-12-29 ｜ 直接推送主线的自动发布

- 在 `ops/cd-main-push` 调整部署条件，直接推送与合并 PR 都检查当前主线同一提交的 push CI，同时核对来源仓库。保留迁移、依赖、工作流变更和切换前复查。
- `python3 -B -m unittest discover -s deploy -v` 10 项通过。ECS 已备份旧控制脚本并安装新版本。主线检查未结束时，预检对 `2f069f1` 返回暂不发布。

## 2026-12-29 ｜ 学者检索正式接入

- 基于主线 `26a3d17`，在正式 `/api/scholars` 增加本人署名机构和主领域筛选，按学者分页后批量查询机构、方向、推荐作品。移除前端模拟环境开关，保留检索回跳。无迁移、依赖或部署配置改动。
- 前端构建、契约校验通过。隔离库 46 项后端回归通过，补充门户移除测试后，目录专项 3 项通过。用正式服务连接隔离样例库，在 390 和 1440 像素宽度从第二页组合筛选，验证学者主页和作品链接返回及清空条件。

## 2026-12-29 ｜ 我的账号自主改密

- 基于 `2ee1d0f`，分支 `feat/account-password`。普通用户、学者和管理员均可在本人账号页修改密码。新增 `POST /api/auth/password`，验证本人会话、CSRF 和当前密码，限流并撤销旧会话。同步接口快照，无数据库迁移。
- 临时 MySQL 运行 `python -m pytest tests/test_accounts.py -q` 19 项通过。Edge 模拟接口校验改密、账号表单和书房共 4 项通过，前端构建及契约检查通过。线上改密验证待发布。

## 2026-12-29 ｜ 学者组合筛选查询优化

- 正式站点确认已加载新版。Wang 加机构与主领域筛选的同一请求两次均约 40 秒。调整为先查维度编号，再按外键筛选。匹配编号超过 512 时回到完整子查询，不截断。筛选结果与数量共用一次窗口查询，翻到越界页仍返回准确总数。
- 目录、发现快照、扩展检索 12 项通过。契约无变化。实际性能以发布后复测为准。

## 2026-12-29 ｜ 千问检索与论文解读（任务号待补）

- 在 feat/qwen-research 增加登录用户自然语言条件预览和论文流式解读。无摘要仅解释题名，按公开状态和内容校验缓存。迁移 103_05 新增调用计数与解读缓存，保留既有发布检查。
- 本地临时 MySQL 相关后端测试 60 项通过。Edge 回归 16 项通过（AI 响应模拟）。另用真实千问和虚构论文跑通移动宽度检索、解读、刷新命中缓存。前端构建、接口契约校验通过。未发布。

## 2026-12-29 ｜ 开放论文阅读（任务号待补）

- 既有论文通过 DOI 或 OpenAlex 编号按需查找开放全文。增加站内 PDF 阅读与下载、HTML 正文及 PDF 文字回退。保持原有公开条件，未变更数据库。
- 隔离库 60 项通过，浏览器开发模式 4 项通过，未启用的管理员采集用例跳过。生产构建在同源安全策略下完成阅读器测试。出版商可用性另做上线验证。
