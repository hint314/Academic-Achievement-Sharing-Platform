# p07 成果检索交付

依据四天分工的第 7 岗与 FR-27～30。本次交付领域筛选、组合检索、稳定分页和独立搜索页。机构筛选、相关性排序及快照分面仍按 SPEC 留待后续。

## 接口与公开范围

沿用公开的 `GET /api/achievements`，无需登录。原有参数、响应结构和默认排序保持兼容。

新增可选参数 `field_id`，取 1～18446744073709551615 的整数主领域 ID。重复参数在领域内取并集，与关键词、类型、年份和开放状态取交集。不存在的合法 ID 返回空列表；空字符串、零、负数、非数字及超出范围返回 422。

```text
GET /api/achievements?q=图检索&field_id=12&achievement_type=paper&year=2025&open_access=OPEN&sort=oldest&page=1&page_size=10
GET /api/achievements?field_id=12&field_id=24
```

响应仍为 `{ "items": [], "total": 0, "page": 1, "page_size": 10 }`，其中 `items` 沿用现行成果摘要。非法参数响应包含 `detail` 与 `errors`，错误字段例如 `query.field_id.0`。示例编号仅用于说明，实际领域 ID 取公开统计 `by_field[].key`。

`search.search_achievements` 接收调用方传入的 `public_condition`。列表与总量共用条件：已发布、未合并，且至少一个来源许可为 APPROVED。题名与作者姓名匹配转义 SQL 通配符。作者使用 EXISTS 查询，多名同名作者不会造成重复成果或计数膨胀。排序先放有年份成果，再按年份升降序、ID 升序排列。

## 页面与接入

- 独立页面：`frontend/src/views/SearchView.vue`，局部样式；复用公共 API 的 `get`。
- 原 `DiscoveryView.vue` 仅作为兼容包装组件。路由、导航、`ResearchView.vue` 和公共 API 无改动，首页 `/` 可直接访问。
- 页面单选领域，切换筛选回到第一页。关键词、类型、领域、年份、开放状态、排序与页码保存在 URL，详情往返及刷新可保留条件。
- 全库统计不可用时，已带领域 ID 的链接仍可查询；统计不参与检索结果计数。清空筛选恢复第一页与默认排序。
- 请求失败显示重试并禁用翻页。筛选更新后，迟到的旧请求不能覆盖新结果。

后端共享入口仅让既有 `achievements` 处理器委托给查询模块，未注册第二条同路径接口。无新增依赖、迁移或数据写入。回退时恢复 `main.py` 原查询和原 `DiscoveryView.vue` 即可。

## 验证

后端固定模拟成果仅写入隔离 MySQL 数据库，覆盖领域并集、组合条件、空结果、参数、作者去重、通配符、排序、分页、草稿、待复核、撤回、合并及来源许可撤销。

前端模块测试覆盖 1366px / 390px 领域筛选与翻页、URL 保留、空结果、失败重试、清空筛选、统计不可用及迟到响应。测试结果与未测范围见 `开发日志/Zmr51.md`。

常规命令见 README。Windows 临时目录过长时，可在 pytest 命令末尾添加 `--basetemp=<较短的专用临时目录>`。真实外部数据联调与最终规模性能测试不属于本次模拟验收。
