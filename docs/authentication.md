# 本地账号与权限

本轮沿用A-1.2的account、portal_authorization及audit_log，新增003迁移中的凭据、会话和限流表。001与002迁移不修改。公开检索、详情、学者门户和统计继续允许游客访问。

## 使用

启动后访问/login或/register。注册账号固定为USER；请求体中附带role、active等额外字段会被拒绝。/account显示当前角色、登录有效期和本人获准维护的门户。

在仓库根目录执行`.\scripts\create-admin.cmd --login-name admin`，交互输入两次12–128字符密码，创建首个管理员。命令使用数据库范围的命名锁串行初始化；已有带凭据的管理员时拒绝重复初始化，用户名重复时也不会将已有账号提升权限。原有system-import没有凭据且处于停用状态，不能网页登录，不列入人工账号管理。

管理员通过/admin/accounts启停普通用户、学者账号，必须填写操作原因并确认。停用操作、删除该账号全部会话和审计在同一事务提交；重新启用不会恢复旧会话。本轮禁止从此入口修改管理员状态，避免停用唯一管理员。

SCHOLAR只表示角色；读取受保护门户仍须命中本人portal_authorization。ADMIN通过明确的管理员规则访问；USER不因存在意外的授权行而获得学者权限。本人授权列表仅显示个人授权，管理员不被伪装成所有门户的认领人。受控门户读取与编辑接口共用资源权限函数。认领提交、补件、撤回与管理员验证/审批现已接入，参见[认领与门户维护](claims.md)。

## 接口

- POST /api/auth/register：注册并登录，201；用户名冲突409；非法字段422。
- POST /api/auth/login：验证凭据并创建新会话。失败统一401，不区分用户名不存在、密码错误或账号停用。
- GET /api/auth/me：返回当前账号、会话到期时间及CSRF令牌。凭据散列、会话原始令牌不进入JSON响应。
- POST /api/auth/logout：校验CSRF并删除当前会话，清除Cookie。
- GET /api/me/portals：本人获准维护的门户列表。
- GET /api/me/portals/{portal_id}：校验角色及资源授权后返回门户预览。
- GET /api/admin/accounts：管理员分页查询具备登录凭据的人工账号。
- PATCH /api/admin/accounts/{account_id}/status：管理员更新active，提供reason并记录审计。

受保护接口未登录、会话过期或账号停用返回401，角色或门户授权不足返回403。注册与登录只接受login_name和password。状态更新只接受布尔active与2–500字符reason。

## 凭据和会话

密码使用Python标准库scrypt，随机16字节盐，参数N=32768、r=8、p=3；选择了[OWASP列出的32 MiB配置](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#scrypt)，校验采用恒定时间比较。密码允许12–128个字符，不做截断或静默去空格。无凭据账号的登录走固定虚拟散列校验。校验错误响应不回显原始请求体。

会话使用32随机字节的令牌，数据库只保存SHA-256摘要；Cookie为HttpOnly、SameSite=Lax、Path=/api，有效期固定8小时。成功登录会替换当前浏览器的旧会话；退出后不可重放。每次受保护请求重新检查账号状态、角色及到期时间，不把浏览器角色显示用作授权依据。前端不在localStorage或sessionStorage中保存密码或令牌。设计参考[OWASP会话管理说明](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)。

写请求要求X-AASP-Client: web，拒绝跨站Fetch Metadata及非允许Origin；已登录的状态变更还校验与会话绑定的X-CSRF-Token。CSRF令牌由身份接口返回，前端只在内存中持有。这兼顾登录CSRF与会话内写入，参考[OWASP的API请求头及同步令牌说明](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)。认证、个人及后台响应设置Cache-Control: no-store。

登录限流按账号每15分钟10次、直接连接IP每15分钟60次；注册按直接连接IP每小时10次。计数保存在MySQL并行锁定，API重启不会清空。429提供Retry-After。当前计数包含成功尝试，适用于本地单实例；不直接信任客户端提供的X-Forwarded-For。反向代理上线时需配置可信代理及独立的入口限流。

## 配置与后续边界

AASP_COOKIE_SECURE默认为false，供127.0.0.1的本地HTTP开发。HTTPS部署须设为true；AASP_ALLOWED_ORIGINS设置明确的前端/API HTTPS来源，不使用通配符。示例见.env.example，已有.env可使用默认值，无须覆盖数据库凭据。

当前没有邮件验证、找回密码、改密或多因素认证。账号身份不等于学者实名认证；认领须经过人工验证与审批，不凭单一学术标识自动授权。审核通过、学者角色与门户授权已在同一MySQL事务中写入。未向开发库写入演示账号或默认管理员密码，密码由本地操作者自行设置。

后端通过临时MySQL库检验真实事务和权限；浏览器通过scripts/test-browser.py使用另一个临时库和独立端口，覆盖注册、刷新保持身份、退出、越权拦截、停用后失效、启用后重新登录及390px布局。测试账号、模拟成果和授权仅存在于临时测试库中。

## 修改本人密码

登录后在“我的账号”选择“修改密码”。输入当前密码、新密码并再次确认。普通用户、学者和管理员使用同一流程。新密码须为 12 至 128 个字符且与当前密码不同。成功后所有设备均需重新登录。

`POST /api/auth/password` 使用当前会话、来源校验、客户端标记和 CSRF 令牌。只接收 `current_password` 和 `new_password`。每账号每 15 分钟最多尝试 5 次。密码更新、会话撤销和成功审计在同一事务提交。拒绝错误的当前密码时记录拒绝结果，审计不写密码内容。
