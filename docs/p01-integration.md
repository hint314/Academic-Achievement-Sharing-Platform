# 1 号 · 后端集成与数据库

分支 `feat/p01-backend-integration` 从业务基线 `0c76b8d` 创建，快进到已包含 8 号统计的 `046dd1e`。9 号为集成替补。仅在本地试接，通过自测和组员审阅后才进入主分支。

## 本机启动与复验

在仓库根目录打开 PowerShell。首次安装依赖按 README 操作。本次使用 Python 3.13 与 MySQL 9.6 独立实例，默认 8.0 安装仍可使用原命令。下列两项配置在启动和停止时须保持一致，切勿指向日常数据库目录。

```powershell
$env:AASP_MYSQL_BIN = 'C:\Program Files\MySQL\MySQL Server 9.6\bin'
$env:AASP_MYSQL_DATA = "$env:LOCALAPPDATA\AASP\p01-mysql96"
./scripts/start-local.ps1
.venv/Scripts/python.exe -X utf8 backend/contract.py
Push-Location backend
../.venv/Scripts/python.exe -m pytest tests -q
Pop-Location
.venv/Scripts/python.exe -X utf8 scripts/test-browser.py
# 用完后在同一终端执行 ./scripts/stop-local.ps1
```

首页 http://127.0.0.1:5173/ ，接口文档 http://127.0.0.1:8000/docs 。单独验收时只运行后端的 `tests/test_integration.py`。测试库由现有夹具创建并销毁，不需导入真实批次。

## 采集任务验收

使用 `feat/p01-collection-integration` 接入 2 号模块。启动方式见 [README](../README.md#管理员采集任务)。浏览器回归前在同一终端设置 `$env:VITE_COLLECTION_TASKS='true'`，隔离库不启动执行器，以便验证创建、停止和刷新后的状态。暂停恢复、超时重试与租约接管使用后端固定样本。真实采集另按[来源与执行器说明](p02-collection-tasks.md)操作。

## 路由交接与撤回

1. 交付独立 APIRouter、请求与响应模型、权限、错误样例和测试。由 1 号在局部实例调用 `create_app(router)`。禁止从业务模块反向导入入口。挂载前后检查访问控制、CSRF、公开条件及原调用方。
2. 测试探针 GET /api/p01-probe 依次返回 404、200（`{"synthetic":true}`）、404。每轮同时检查健康、检索、统计和参数错误。默认应用不含探针。失败时移除额外路由并重新创建应用，重启进程，再校验快照。
3. 7、8 号复用现有 GET 路径，委托原函数调用新逻辑。同方法、同路径的二次注册会阻止启动。正式变更由 1 号核对 contracts.py、SPEC、前端类型及调用方，评审后再生成快照。

## 迁移与故障恢复

保留 001–004，设计包 schema.sql 仅供对照。新增文件如 `104_01_import.sql`，岗位前缀 101–111，个人序号 01–99。脚本按文件名排序，同表或跨模块依赖先协调。现有执行器只支持分号分隔的简单 SQL，字符串内分号和存储过程不适用。

在空库建表，再在已应用基线的测试库追加临时 101_99 脚本，插入一行并重跑，仍须只有一行。缺失、篡改已执行文件或重号时先恢复原件并检查迁移记录。MySQL DDL 可隐式提交，执行中断后先停写并核对实际表结构、备份和 schema_migration。兼容时保留已应用脚本，仅撤回业务入口。否则在副本验证补偿迁移或备份恢复，核对数据后再切换，禁止删除生产迁移记录来强制重放。

## 二阶段管理员审计查询

管理员登录后可用同一浏览器会话请求以下地址。未登录返回 401，非管理员返回 403，响应禁止缓存。该接口只读，无需 CSRF 令牌。

```http
GET /api/admin/audit-logs?start_at=2026-12-19T16:00:00Z&end_at=2026-12-20T16:00:00Z&actor_id=42&result=FAILED&page=1&page_size=20
```

示例筛选北京时间 12 月 20 日操作者 42 的失败记录。所有条件均可省略，组合时须同时满足。

- `start_at` 含起点，`end_at` 不含终点。使用带时区的 ISO 8601 时间，返回 UTC。起点不早于终点时返回 422。
- `actor_id` 为正整数账号 ID。`result` 可选 SUCCESS、REJECTED 或 FAILED。
- 按创建时间倒序，同一时刻按 ID 倒序。页码从 1 开始，每页默认 20 条，最多 100 条。越界页返回空数组并保留筛选后的总数。

以下为合成响应示例。未识别操作者或无目标时对应 ID 为 null。SQL 只选取下列摘要字段，排除原始详情和追踪标识。

```json
{
  "items": [{
    "id": "75", "actor_id": "42", "entity_type": "account", "entity_id": null,
    "action": "LOGIN", "result": "FAILED", "created_at": "2026-12-20T01:00:00Z"
  }],
  "total": 1, "page": 1, "page_size": 20
}
```

### 迁移与回退记录

2026-12-20 在本机 MySQL 9.6.0 的随机隔离库执行。于 backend 运行 `../.venv/Scripts/python.exe -X utf8 -m pytest tests/test_audit_query.py tests/test_integration.py -q`，21 项通过。

| 场景 | 操作与结果 |
| --- | --- |
| 空库 | 依次应用 001–004、102_01、106_01。管理员会话可分页筛选，同一时刻的两条失败记录分列两页，敏感夹具值未出现在响应中。 |
| 升级库 | 仅应用 001–004，创建管理员和历史审计记录。恢复完整迁移目录，升级并重放，确认 review_command 表存在，原审计 ID、动作及目标 ID 仍可查。 |
| 迁移检查 | 验证重复编号、非法编号、已应用脚本被改写或缺失均会被拒绝。测试结束后未残留 aasp_test_ 库。 |

本次复用 001 的 audit_log，无新增迁移。回退时撤销 main.py 中 audit_router 的导入和注册及对应查询模块、响应模型和测试，用 `backend/contract.py --write` 重新生成快照后复查。保留表和历史记录。

## 交接状态

| 岗位 | 本地状态 | 接入条件 |
| --- | --- | --- |
| 8 统计 | 主分支已含实现 | 复验概览、权限撤销和快照 |
| 2 任务、10 管理页 | 默认应用已接入 | 管理员创建和停止，真实来源由执行器单独验证 |
| 3 采集、4 导入、5 清洗 | 在线执行器和独立快照导入并存 | [批量入库与质量对账](p05-quality.md#与-4-号二阶段导入程序联调)使用当前仓库代码 |
| 6 复核 | [三个管理员接口](p06-reviews.md)已注册 | 正式导航与列表权限已验证，云端审批流程由 11 号复测 |
| 7 检索 | 默认检索已接入 | 核对审批后公开结果和统计 |
| 9 前端、11 验收 | 现有页面和回归可用 | 新模块就绪后以可追溯真实记录复验全链路 |

## 三阶段审计汇总

在已配置项目数据库的可信终端，从仓库根进入 backend。用现有管理员会话运行，按提示粘贴同一环境的 aasp_session 值，输入隐藏。无需启动 Web 服务。自动化运行由凭据管理工具向子进程注入 AASP_AUDIT_SESSION，勿把会话写入命令行、仓库或截图。

```powershell
Set-Location backend
../.venv/Scripts/python.exe -X utf8 -m app.audit_summary --start-at 2020-01-01T10:00:00Z --end-at 2020-01-01T11:00:00Z
```

两个时间均必填，使用带时区的 ISO 8601 格式。时间转 UTC 后含起点、不含终点。时间参数错误退出码为 2，会话缺失、失效、非管理员或数据库读取失败返回 1，错误写入标准错误。成功返回 0，标准输出为 JSON。命令复用现有会话校验和管理员权限，按操作和结果在数据库分组，仅读取计数及分组字段。failed 仅计 FAILED，rejected 单列 REJECTED（如登录被拒）。两者都计入 total。

### 脱敏示例与复验

以下输出对应隔离测试 test_boundaries 的合成数据。09:59 和 11:00 的 LOGIN 失败均在范围外，10:00 登录成功和 10:30 导入失败计入。实际命令读取当前配置库，不插入示例记录。

```json
{
  "start_at": "2020-01-01T10:00:00+00:00",
  "end_at": "2020-01-01T11:00:00+00:00",
  "total": 2,
  "failed": 1,
  "rejected": 0,
  "groups": [
    {"action": "IMPORT", "result": "FAILED", "count": 1},
    {"action": "LOGIN", "result": "SUCCESS", "count": 1}
  ]
}
```

在 backend 使用本地隔离测试配置运行以下命令。

```powershell
../.venv/Scripts/python.exe -X utf8 -m pytest tests/test_audit_query.py tests/test_audit_summary.py tests/test_integration.py -q
```

空审计表与无匹配窗口均返回三个零计数和空数组。混合样本共 210 条，按每页 100 条核对三页明细，成功、失败和拒绝各 70 条。对账期间应选定无新增写入的历史窗口，分页与汇总使用独立连接。大窗口可能扫描大量历史行，本地功能验收未测云端耗时。

回退时停用命令，移除 audit_summary.py 和对应测试，将 audit_query.py 的窗口条件恢复到原分页函数内。保留二阶段接口和全部历史记录，无数据库或契约变更。
