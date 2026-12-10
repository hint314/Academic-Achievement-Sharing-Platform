# Academic Achievement Sharing Platform

AASP 学术成果分享平台。当前工程版本0.1.0，采用Python FastAPI、Vue 3/TypeScript和MySQL 8，沿用第一小组需求及A-1.2数据设计。

## 当前可运行内容

少量公开论文导入、来源与处理结果留存、成果检索/类型与年份过滤/稳定分页、详情、学者门户和基础数据概览。登录、认领管理、完整异步治理、CSS和云部署按docs/implementation.md继续实现。

## 本机启动

需要Python 3.11、Node 24及MySQL 8.0.16+。Windows脚本使用本机MySQL Server 8.0安装目录，运行数据位于LocalAppData/AASP/mysql，原始元数据及日志位于runtime。MySQL监听127.0.0.1:33077，应用使用独立数据库账户，随机密码保存在被Git忽略的.env。

首次安装依赖，在仓库根目录执行。

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci
```

启动本地数据库及前后端。

```powershell
./scripts/start-local.ps1
```

前端地址为http://127.0.0.1:5173，API文档为http://127.0.0.1:8000/docs。使用既有MySQL时按.env.example配置DATABASE_URL，再从backend目录执行数据库迁移和uvicorn。

## 导入首条真实样本

从backend目录执行。命令使用OpenAlex单作品公开API，来源和许可记录见docs/data-sources.md。采集器支持AASP_HTTP_PROXY，Windows下也读取当前系统代理。

```powershell
../.venv/Scripts/python.exe -m app.cli collect-openalex --work-id W2741809807 --limit 1
```

默认搜索采样命令为collect-openalex --query "software engineering" --limit 10，另一来源为collect-dblp。遇到限流或人机验证时明确报错，按来源要求处理。大量采集前需确认许可、配额并配置密钥。

## 验证

后端测试会新建随机命名的aasp_test_数据库，测试后删除该测试库，使用本地工程生成的管理凭据。

```powershell
cd backend
../.venv/Scripts/python.exe -m pytest tests -q
cd ../frontend
npm.cmd run build
npm.cmd run test:e2e
```

浏览器测试需要本机Edge、已启动的前后端及一条已导入样本。停止服务使用scripts/stop-local.ps1，数据库与原始数据保留。

当前测试覆盖公开链路、来源许可收紧、重复与变化数据、隔离复核、参数和迁移重放。完整验收规模、P95目标和所有业务功能尚待对应阶段验证。
