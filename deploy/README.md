# AASP 主线自动发布

GitHub Actions 检查代码，华为云 ECS 上的 `aasp-cd.timer` 在开机 2 分钟后首次检查，此后每轮结束 5 分钟后再次检查。发布不依赖 CodeArts。提交仓库不会自动安装或替换 ECS 上的控制器。

## 发布条件

1. 控制器接受当前 `main` 上的直接推送和合并提交。两者都要求同一提交的 GitHub 工作流 `454662175` 由 push 触发并成功。无需逐次人工批准或登记直推清单。所有能写入主线的成员都能触发应用发布，团队应核对仓库写权限。
2. 只允许从现网提交向其后继版本发布。纯文档、测试和控制器改动不切换应用。工作流摘要变化、数据库迁移、Python 依赖变化、代理策略不符或 GitHub 不可达时停止。构建完成、候选预热和切换过程中再次核对主线及检查结果。
3. 安装前核对 `git rev-parse HEAD:.github/workflows/verify.yml` 与 `publish.py` 的 WORKFLOW 相等，控制文件使用 LF。先在隔离 Linux 验证 systemd 单元、失败恢复、日志和 Nginx。单独安排 ECS 控制器升级并备份原件。
4. 冻结期间保留 `/opt/aasp-cd/paused` 并停止定时器。有 `pending` 时先核实恢复状态。新控制器忽略旧批准文件，恢复调度前须核对现网至主线的累计变更，下一轮可能直接发布最新合格版本。

主线 CI 通过后，控制器在每次抓取前检查本地 main。只有本地引用能解析为提交且完整 SHA 与 GitHub 主线一致时才复用。引用缺失、读取返回非零或版本不符时仍从 GitHub 抓取 main。两条路径都再次核对版本、祖先关系和工作流摘要。

已安装的控制器将 `backend/maintenance` 纳入应用变更检测。修改该目录会触发候选构建，发布过程不会执行维护脚本。仅更新 `deploy/` 和开发日志时，定时器核对通过后跳过应用切换。

## 预检网络重试

初次读取主线、查询 CI 和抓取 Git 遇到暂时性网络错误时，分别最多重试两次，间隔 2 秒、5 秒。API 满 60 秒、Git 满 120 秒后不再安排本轮重试。每次等待后先检查暂停与恢复标记。构建、预热、切换和回退不参与网络重试。

Git 首次按默认协议抓取，再尝试 HTTP/1.1，最后使用 HTTP/1.1 与 Git 协议 v0。三次均使用同一 GitHub HTTPS 地址并保留证书校验。每次只对本次命令配置低速检测（连续 15 秒低于 1 字节/秒）。Linux 的 timeout 在 35 秒时终止抓取进程组，另留 3 秒清退。安装前确认有 GNU timeout。权限、证书、限流和未知错误不在本轮重试。

若三次都失败，现网继续使用原版本。定时器下一轮会重新读取最新主线和 CI，符合条件后重新同步，无需清空缓存或手工更新引用。网络持续不可用时不会发布。排查时查看 `journalctl -u aasp-cd.service` 中的抓取序号和错误类型。回退时先确认发布服务空闲且没有待恢复记录，再原子换回备份的控制器并校验摘要。

## 访客验收

公网 HTTPS 直接访问，首页、欢迎页、概览、检索与详情均无需统一口令。保留 API 限流和应用账号权限。前端路由返回页面外壳不能证明管理权限，未登录请求 /api/auth/me 和 /api/admin/accounts 均应返回 401。

/opt/aasp-cd/guest.json 使用 root 所有、权限 0600 的普通文件，只需 host 字段，值为证书对应的公网 IP。检查器不发送凭据，不跟随重定向，核验 TLS、公开页面与入口资源字节、成果检索与详情、统计及匿名权限边界。确认 ECS 可回访公网 HTTPS，失败即停止。另用浏览器复核异步资源、刷新和移动布局。

前端在独立低权限 aasp-cd 账号中用 Node 24、npm ci 和 npm run build 构建，沿用现网关闭采集管理入口的设置。Python 沿用 /opt/aasp/venv，环境文件保持原位。新版本放在 /opt/aasp/releases/<完整提交号>，共享 runtime 指向 /var/lib/aasp/runtime。切换前先经过下述就绪检查，切换后复核进程工作目录、数据库、分类分页和 Nginx 本地首页。

### 可选的访客资源压缩与缓存

以下是独立的 Nginx 配置片段，合并代码不会自动安装。先备份现有访客配置，核对没有发布任务或待恢复记录，在隔离实例检验后再安排切换。保留原本的证书、安全响应头、限流、代理头和方法约束。

1. 在 HTTP 上下文引入 [guest-cache.map](guest-cache.map)。在原访客 HTTPS 的 server 层将原先的 `add_header Cache-Control "no-store" always;` 替换为 `add_header Cache-Control $aasp_cache_control always;`。不要在子路径重设安全头。只有指纹文件、允许的类型和成功状态满足规则且没有上游 Set-Cookie 时才允许浏览器长期复用。
2. 将 [guest-gzip.inc](guest-gzip.inc) 放在独立的 Nginx 片段目录。在已有的前端 `location /` 内增加 `include /etc/nginx/snippets/guest-gzip.inc;`。静态页面继续使用 no-store。
3. 在原有 `location ^~ /api/` **内部**添加下列精确匹配。保留父级的上游与请求和连接限额，不对整个 API 启用压缩。子路径显式指定上游，避免请求落到静态目录。该段须直接写在访客配置里，发布控制器切换候选端口时会一起替换两处上游。

```nginx
location = /api/statistics {
    proxy_pass http://127.0.0.1:8000;
    include /etc/nginx/snippets/guest-gzip.inc;
}
```

4. 使用 `nginx -t` 校验。对照 identity 和 gzip 请求解压后的内容，检查 Vary、安全头、匿名管理接口 401、404 和带 Cookie 的响应不缓存。用浏览器普通导航复访，指纹 JS、CSS 应命中缓存，HTML 和 API 应重新请求。分别验证常规和候选端口，发生异常恢复原配置并复验。不要覆盖已有的同名片段。

## 候选服务预热

控制脚本由运维人员单独安装。仅 ECS 发布流程启动临时单元 aasp-cd-candidate.service，在回环端口 18002 运行 app.candidate:create。普通开发和主服务入口保持不变。需要有效的检索投影和统计维度、可用的公开论文及固定的两个 Nginx 代理配置。预热会读取检索投影的主索引，数据库缓冲池可在进程间复用，应用表结构缓存仅属于各自的进程。生产环境不跑并发基准。

候选服务启动前校验快照版本、投影数量及统计总量。读索引限时 20 秒。就绪探测确认候选进程目录、健康接口和分类查询，复核主线、CI 与配置后才临时转发 API。等待原连接退出后再切换 current 和重启主服务。主服务通过检查后恢复原代理并停止候选。主服务与回退均失败时保留候选，人工检查代理、版本和进程后再操作，不得直接停止仍在接流量的候选。

发布前备份当前版本、控制文件及两份代理原件。回退时先暂停新发布并核实发布锁，保留可用上游，恢复已核验旧版本及控制文件，核对健康和首页后恢复原代理。检查两个入口的鉴权和限流，清退临时连接后再恢复发布。恢复旧控制器前核对其主线准入规则。候选失败后同一提交目录保留，避免定时器盲目重试。

## 异常恢复

变更代理前，pending 原子保存旧版、目标和代理内容摘要。正常失败触发回退，进程被杀或启动超时后由服务的 ExecStopPost 在同一互斥锁下执行 --recover。仅有 pending 才尝试恢复，遇到外部修改拒绝覆盖。恢复后保留暂停标记。回退失败会写入 journal 严重级别告警并保留记录，需要值守人员处理，未接入外部通知。

整机断电不会运行 ExecStopPost。重启后若发现 pending，先冻结定时器，检查 current、两个代理、候选端口、服务状态和备份。确认无其他操作并取得恢复授权后才可运行 python3 -I /opt/aasp-cd/publish.py --recover。该操作可能重启服务。复核 HTTPS 和日志，确认无未结恢复记录后再申请解冻。不得手工清空 pending 掩盖故障。

## 运维

在 ECS 上执行以下只读命令。

```bash
systemctl list-timers aasp-cd.timer
journalctl -u aasp-cd.service -n 30 --no-pager
readlink -f /opt/aasp/current
curl -fsS http://127.0.0.1:8000/api/health
```

暂停发布可创建 /opt/aasp-cd/paused 文件，恢复前先确认主线。该标志不打断正在切换的服务。停用定时器可执行 systemctl disable --now aasp-cd.timer。预演命令为 python3 -I /opt/aasp-cd/publish.py --rehearse，仅构建，不切换。手动触发 systemctl start aasp-cd.service 可能真正发布。

切换失败时脚本尝试切回旧版本并重启。若回退失败或进程意外终止，暂停定时器，核实旧版本路径后由管理员恢复 current 并重启 aasp-api，再检查首页及 API。已尝试切换的版本目录保留，不反复发布同一失败版本。定期检查磁盘，保留当前和回退版本，可用空间不足 5 GiB 时暂停构建。

## 本地验证

```bash
python3 -B -m unittest discover -s deploy -v
AASP_CD_USE_GH=1 python3 -I deploy/publish.py
```

第二条使用本机 gh 只读查询主线和 CI。不要把本地 gh 登录目录或 SSH 密钥复制到部署目录。

### Linux 隔离演练

deployment-tests 在 GitHub 托管的临时 Ubuntu 运行器验证单元文件，以普通运行器账号运行瞬时 systemd 单元。仅切换临时目录内的链接和代理文件，注入启动失败及 SIGKILL，验证 ExecStopPost 恢复旧链接、旧代理并留下暂停标记。应用进程重启、健康查询、Nginx 重载由测试替身接管。该演练不连接 ECS 或数据库，也不检查生产凭据。
