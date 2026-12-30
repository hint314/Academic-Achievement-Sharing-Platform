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

仅初次读取主线、查询 CI 和抓取 Git 遇到暂时性网络错误时，分别最多重试两次，间隔 2 秒、5 秒。自首次调用起，API 满 60 秒、Git 抓取满 120 秒后不再安排重试，不中断已开始的请求。Git 进程超时、权限、证书、限流和指定 Retry-After 的响应留待下一次定时检查。等待后重新检查暂停和恢复标记。抓取后仍核对提交，构建、候选预热、切换及回退不参与重试。

## 访客验收

公网 HTTPS 直接访问，首页、欢迎页、概览、检索与详情均无需统一口令。保留 API 限流和应用账号权限。前端路由返回页面外壳不能证明管理权限，未登录请求 /api/auth/me 和 /api/admin/accounts 均应返回 401。

/opt/aasp-cd/guest.json 使用 root 所有、权限 0600 的普通文件，只需 host 字段，值为证书对应的公网 IP。检查器不发送凭据，不跟随重定向，核验 TLS、公开页面与入口资源字节、成果检索与详情、统计及匿名权限边界。确认 ECS 可回访公网 HTTPS，失败即停止。另用浏览器复核异步资源、刷新和移动布局。

前端在独立低权限 aasp-cd 账号中用 Node 24、npm ci 和 npm run build 构建，沿用现网关闭采集管理入口的设置。Python 沿用 /opt/aasp/venv，环境文件保持原位。新版本放在 /opt/aasp/releases/<完整提交号>，共享 runtime 指向 /var/lib/aasp/runtime。切换前先经过下述就绪检查，切换后复核进程工作目录、数据库、分类分页和 Nginx 本地首页。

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
