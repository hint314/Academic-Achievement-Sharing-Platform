# 知源文档中心

[项目首页](../README.md) · [在线检索](https://1.92.139.253/) · [本机启动](../README.md#本机启动) · [回归与验收](../README.md#验证)

## 从哪里开始

- **准备演示**　[检索示例](../README.md#检索示例) · [功能演示](../README.md#功能演示) · [账号与权限](authentication.md) · [门户认领](claims.md)
- **准备开发**　[团队协作规范](../团队协作规范.md) · [开发约定](../AGENTS.md) · [设计基线](baseline.md) · [模块 SPEC](specs.md) · [接口快照](openapi.json)
- **准备交付**　[流水线定义](../.github/workflows/verify.yml) · [部署与回退](../deploy/README.md) · [期末复验](final-acceptance.md) · [工程实践](p03-acceptance.md)

## 按模块找代码

### 页面与路由

[Vue 3 + TypeScript](../frontend/src/App.vue) · [路由](../frontend/src/router/index.ts) · [API 客户端](../frontend/src/api.ts)

[前端调试](../frontend/README.md) · [采集页面交接](p10-collection-handoff.md)

### 接口与数据库

[FastAPI 入口](../backend/app/main.py) · [迁移目录](../backend/migrations/)

[设计基线](baseline.md) · [模块 SPEC](specs.md) · [OpenAPI](openapi.json)

### 采集与导入

[在线采集](../backend/app/collect.py) · [批量导入](../backend/app/batch_import.py)

[论文采集](collection-03.md) · [多分片对账](p04-phase3-import.md) · [任务响应](examples/task.json)

### 清洗与复核

[质量规则](../backend/app/quality.py) · [候选匹配](../backend/app/matching.py) · [复核](../backend/app/reviews.py)

[质量联调](p05-quality.md) · [分类样例](examples/catalog.json)

### 检索与统计

[成果查询](../backend/app/search.py) · [学者与机构](../backend/app/discovery.py) · [统计快照](../backend/app/statistics.py)

[检索设计](p07-search.md) · [准确率验收](p03-p0.md)

### 从数据到公开结果

- **准备数据**　[来源与许可](data-sources.md) · [采集任务](p02-collection-tasks.md) · [批量导入](p04-batch-import.md) · [云端采集](cloud-bulk.md) · [扩采前检查](million-preflight.md)
- **确认归属**　[消歧规则](p05-disambiguation.md) · [人工复核](p06-reviews.md) · [后端接入与审计](p01-integration.md)
- **验证展示**　[检索增量更新](search-incremental.md) · [访客性能](guest-performance.md) · [合作关系](p08-cooperation.md)

## 协作与历史记录

[实施记录](implementation.md) · [第一阶段分工](parallel.md) · [第一阶段验收](p11-acceptance.md) · [日志模板](../开发日志/_模板.md) · [填写示例](../开发日志模板.md)

历史截图用于对照版本，当前交互见[在线图谱](https://1.92.139.253/graph)。

[成果检索](../开发日志/p11/search-1366.png) · [成果详情](../开发日志/p09-v2/p09-detail-1366.png) · [学者门户](../开发日志/p09-v2/p09-scholar-390.png) · [采集管理](../开发日志/p10-v2/collection-desktop.png) · [成果复核](../开发日志/p09-v2/p09-reviews.png)
