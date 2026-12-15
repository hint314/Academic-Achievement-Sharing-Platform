# AASP 协作约定

- 使用中文。开工先读 README.md、docs/baseline.md 和本模块 SPEC，核对 Git 状态与近期提交。遇到契约冲突先记录差异并确认，禁止各端自行改名。
- Vue 3 + TypeScript 经 frontend/src/api.ts 访问 /api，FastAPI 入口为 backend/app/main.py，采集由 collect.py 写入 MySQL 8。公开查询共用 public_condition，受控操作复用 auth.py 和 claims.py。
- 现行契约见 docs/openapi.json。先约定字段、权限、异常与验收，再改代码。新增接口同步前后端、契约、测试和需求追踪。规划接口不得当作已上线能力。
- 保留历史迁移，新增迁移先协调编号。仅使用隔离测试库，凭据放环境变量，禁止提交个人材料和密钥。
- 按 README 运行契约校验、后端测试和前端构建。涉及交互时补跑浏览器测试。交付说明改动、验证结果和未验证项。
- 维护策略为实质变更后自动同步。架构、接口、关键约束或验证方式发生实质变化时，自动更新本文件并在交付时说明。
