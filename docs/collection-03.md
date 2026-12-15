# 3 号 · OpenAlex 论文采集与验收

对应[模块需求](specs.md)中的 FR-01、FR-06，负责采集与交付，清洗和入库由下游完成。使用仓库 README 的后端 Python 环境，从仓库根目录运行。无需启动数据库或 Web 服务。

## 生成与复验

```powershell
.venv/Scripts/python.exe scripts/collect_papers.py --count 50 --output runtime/papers-first
.venv/Scripts/python.exe scripts/collect_papers.py --offline --count 500 --output runtime/papers-all
.venv/Scripts/python.exe scripts/verify_papers.py runtime/papers-all --cache runtime/openalex-cache
```

首次在线运行只下载两个固定分片，约 10 MiB。默认复用本地缓存，每次核验 SHA-256。指定 `--offline` 禁止联网。输出目录必须尚不存在。若官方轮换快照，使用归档中的 `openalex-cache` 和 `--cache` 指定路径。遇到限流或摘要变化立即停止，查看 failures.jsonl，先核对许可、Retry-After 和官方清单。仅接收带 index.json 且校验通过的批次。

[OpenAlex 公开快照](https://help.openalex.org/access/snapshot/) · [元数据许可](https://help.openalex.org/access/pricing/) · [Works 清单](https://openalex.s3.amazonaws.com/data/jsonl/works/manifest.json)

2026-10-14 快照中选取两个更新日期的分片。保留有 DOI、题名、出版日期、分类、出版来源以及作者与机构标识的 article，限制每篇 1 至 20 位作者。排除标记为撤稿或附属材料的记录，排除同篇作者标识重复、作者缺机构或机构信息不全的记录。按作品 ID 和小写 DOI 去重，再以固定种子打乱。用于联调，学科和年份分布受选片与字段筛选影响。CC0 适用于元数据，交付不含论文全文。

## 接收文件

- 4 号解压到 runtime 下的新目录。运行 `python scripts/verify_papers.py 解压目录` 做本地检查，加 `--cache` 可重新从原始分片生成并逐字节核对。按 index.json 的 batches 顺序读各目录中的 manifest.json 和 records.jsonl。仅导入这类 records 文件。
- 5 号独立解压副本，结果另存。按 batch_id 和从 1 开始的行号对账。记录中 id 与 source_url 相同，snapshot.part 和 snapshot.line 指向原始 gzip 解压后的行。数据保留 collect.py 所需元数据，未按姓名猜补机构。
- 每批最多 50 条，UTF-8 无 BOM。首批是全量的第 001 批，已接收首批时从 002 继续。真实批次 synthetic=false，和模拟样例分开。原始快照、交付文件和日志均不入 Git。
