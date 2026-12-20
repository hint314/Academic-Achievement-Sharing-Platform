# 开发日志 · @skdfndh

## 2026-12-20 18:05 ｜ #17 ｜ 二阶段多分片下载与续传

- 3 号负责 FR-01、FR-06 的快照下载环节。共同基线 `8c39576`，分支 `feat/p03-snapshot-v2`，目标 `feat/p11-cloud-bulk`。关联 [#17](https://github.com/hint314/Academic-Achievement-Sharing-Platform/issues/17)。
- 原下载器遇到等长但 CRC 错误的临时文件会反复校验失败。现在 `scripts/fetch_snapshot.py` 将坏片改名为唯一的 `.corrupt` 文件，保留排查证据，下次从头下载该片。ETag 变化时停止该片，核实新清单后另选缓存目录。原单片命令仍可用。
- 新入口 `scripts/fetch_snapshots.py` 读取缓存目录内的 manifest.json，按传入顺序去重。每次运行串行下载，预算统计读取的压缩分段正文，含断流后重试消耗，排除 HTTP 头、网络协议开销和本地缓存。一个缓存目录仅运行一个下载进程。预算不足时保留断点，再次执行时指定新预算。
- 给 4、11 号的交接物是每次运行生成的 `snapshot-report.json`。只从 `files` 读取 part、file、size 和 sha256，交给现有单片入库命令逐片复验。failures 记录错误，pending 记录等待预算的分片，downloaded_bytes 和 retries 是本次总量。没有改动接口、迁移、前端或云端配置。

### 验收记录

在安装项目依赖的 Python 3.11 环境中，从 backend 目录执行。第一条仅使用本地模拟，第二条需要按 README 配置隔离 MySQL。

```sh
python -m pytest --noconftest tests/test_fetch_snapshots.py tests/test_cloud_collect.py::test_snapshot_resume_and_version_guard -k "not mysql_handoff" -q
python -m pytest tests/test_fetch_snapshots.py tests/test_cloud_collect.py tests/test_collection_tasks.py tests/test_quality.py tests/test_quality_import.py tests/test_quality_demo.py -q
```

- 离线 8 项通过。两个 gzip 各 302 字节，分别下载 64 字节后模拟断网，合计重试 10 次，首次累计下载 128 字节。恢复后均从偏移 64 续传。CRC 错误的文件未发布，重跑恢复。版本变化、范围请求被忽略及 412 均被拦截。
- 限额 315 字节时第一片完成，第二片只写 13 字节。下次限额 289 字节，首片复用缓存，第二片从偏移 13 完成。另测响应中断已读 4 字节，17 字节预算仅剩 13 字节可重试。
- MySQL 8.0.45 隔离回归 49 项、10 个子测试通过，另有 Starlette 的 httpx 弃用提示。新增 test_mysql_handoff 将两份下载结果分别交给 cloud_collect.process，写入 2 条成果，并用 FakeClient 逐批复验证据。根目录执行 `python backend/contract.py`，30 条路径、33 个操作一致。
- HTTP 与 OBS 均用模拟服务。未执行真实云端批次，云端复测由 11 号安排。若需回退，停止批量入口，在新缓存目录使用基线的单片命令，保留原目录供核验。
