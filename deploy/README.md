# AASP 自动发布

ECS 上的 systemd 定时器每轮结束后约五分钟再次检查 GitHub。无需向 GitHub 提供服务器密钥。控制文件安装在 /opt/aasp-cd，由 root 管理，仓库变更不会自动更新控制脚本。无需改动 verify.yml。

## 发布条件

只处理当前 main 最新提交，直接推送与合并 PR 均可触发。要求本仓库工作流 454662175 在同一提交上的 main push 检查成功。PR 分支检查通过不能代替主线检查。后续推送可取代还在等待的版本。能写入 main 的成员可通过发布影响线上应用，请控制写入权限。GitHub 不可达或匿名查询限流时，当前版本继续服务。

发布前核对 Git 历史、CI 文件版本、backend/migrations 和 backend/requirements.txt。有迁移或 Python 依赖变更时暂停，需负责人确认后手动升级基线。可选 SQL 不会自动执行。现有采集进程不会主动重启。

前端在独立低权限 aasp-cd 账号中用 Node 24、npm ci 和 npm run build 构建，沿用现网关闭采集管理入口的设置。Python 沿用 /opt/aasp/venv，环境文件保持原位。新版本放在 /opt/aasp/releases/<完整提交号>，共享 runtime 指向 /var/lib/aasp/runtime。切换前先经过下述就绪检查，切换后复核进程工作目录、数据库、分类分页和 Nginx 本地首页。

## 候选服务预热

控制脚本由运维人员单独安装。仅 ECS 发布流程启动临时单元 aasp-cd-candidate.service，在回环端口 18002 运行 app.candidate:create。普通开发和主服务入口保持不变。需要有效的检索投影和统计维度、可用的公开论文及固定的两个 Nginx 代理配置。预热会读取检索投影的主索引，数据库缓冲池可在进程间复用，应用表结构缓存仅属于各自的进程。生产环境不跑并发基准。

候选服务启动前校验快照版本、投影数量及统计总量。读索引限时 20 秒。就绪探测确认候选进程目录、健康接口和分类查询，复核主线、CI 与配置后才临时转发 API。等待原连接退出后再切换 current 和重启主服务。主服务通过检查后恢复原代理并停止候选。主服务与回退均失败时保留候选，人工检查代理、版本和进程后再操作，不得直接停止仍在接流量的候选。

发布前备份当前版本、控制文件及两份代理原件。回退时先暂停新发布并核实发布锁，保留可用上游，恢复已核验旧版本及控制文件，核对健康和首页后恢复原代理。检查两个入口的鉴权和限流，清退临时连接后再恢复发布。恢复旧控制器前核对其主线准入规则。候选失败后同一提交目录保留，避免定时器盲目重试。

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
