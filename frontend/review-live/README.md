# 成果复核真实接口验收 · FR-06～15、34～36

基线 8ff8ea9，指定的 5651b2b 版本两份复核测试与此基线一致。仅覆盖成果复核，不涉及认领。保留原模拟异常测试。

## 复现

安装 backend/requirements.txt、frontend 下 npm ci 和 Edge 或 Chrome。使用本机隔离 MySQL，按仓库本地启动说明配置 DATABASE_URL 和 AASP_LOCAL_ROOT_PASSWORD，需具备临时库创建和删除权限。端口 5198 和 8198 需空闲。默认 Edge，Chrome 设置环境变量 AASP_BROWSER=chrome。可用 AASP_QA_OUTPUT 指向独立证据目录，默认 frontend/test-results/review-live。

在 backend 下用项目 Python 执行：

    python -m pytest tests/test_reviews.py -q
    python tests/run_review_e2e.py

入口复用 temporary_mysql_database，创建随机库并迁移，造数后启动 FastAPI 与 Vite，结束时停止服务并删除临时库。不要直接执行浏览器文件。原模拟套件在 frontend 启动 Vite 后用 npm run test:e2e -- reviews.spec.ts 运行。

## 本机实测与断言

MySQL 9.6、Chrome、Python 3.12。原后端 10 项、模拟浏览器 8 项、新增真实链路 1 项均通过。登录使用真实接口，三个独立浏览器上下文，正式路由 /admin/reviews，无请求拦截。

| 操作 | 请求结果 | 断言及截图 |
|---|---|---|
| 普通用户访问和审批 | GET 403、POST 403 | 页面转至 /forbidden，01-denied.png |
| 管理员甲批准候选重复，乙在同一版本 1 驳回 | 200、409 | 重读显示已批准，不能再次操作，02-conflict.png |
| 第二条待审来源变更，夹具仅把版本 1 更新为 2 | 旧版驳回 409 | 旧确认消失，03-pending-conflict.png |
| 乙核对并重新确认版本 2 | 驳回 200 | 03-reconfirm.png，刷新后待审为空，全部状态下核对两条说明和状态，已批准.png、已驳回.png |
| 数据库核对 | 两条命令、两条成功审计 | 逐条匹配对象、操作者、动作、结果和版本，PASSED 版本 2、REJECTED 版本 3 |

requests.json 只记录请求动作和状态。audit.json 仅保留动作、状态、版本。截图遮盖账号、外部标识和复核人。两会话先后提交相同版本，未做同时发包压力测试。没有连接云端。
