"""按指定顺序下载 works 分片，每次执行按读取的压缩响应正文计量，含失败重试。

python scripts/fetch_snapshots.py --directory CACHE --max-bytes 8388608 PART1 PART2
进度写入标准错误。本次实收含重试，剩余按清单总量减去本地已保存量估算，缓存仍需校验。
超长响应拒绝写入，超出本次预算的实收字节记入 overrun_bytes。
目录中需有 manifest.json。同一缓存目录一次只运行一个下载进程。
重复原命令可续跑。snapshot-report.json 仅列出本次选片，files 可交给下游，
failures 需排查后重跑，pending 等待新预算。退出码 0 完成、1 存在失败、2 预算用尽或参数错误。
"""
import argparse
import json
import sys
import time
from pathlib import Path

import httpx

from fetch_snapshot import PART, Budget, BudgetReached, SnapshotChanged, download

PREFIX = 's3://openalex/data/jsonl/works/'


def cached_bytes(directory, part, size):
    if not PART.fullmatch(part) or not size:
        return 0
    target = directory / part.replace('/', '_')
    path = target if target.exists() else target.with_suffix('.partial')
    try:
        if not target.with_suffix('.etag').is_file():
            return 0
        length = path.stat().st_size
        return length if length <= size else 0
    except OSError:
        return 0


def run(directory, parts, max_bytes):
    if type(max_bytes) is not int or max_bytes < 0 or not parts:
        raise ValueError('需要非负字节预算和至少一个分片')
    manifest = json.loads((directory / 'manifest.json').read_bytes())
    entries = {entry['url']: entry for entry in manifest['files']}
    if len(entries) != len(manifest['files']):
        raise ValueError('清单中存在重复路径')
    budget = Budget(max_bytes)
    report = dict(max_bytes=max_bytes, files=[], failures=[], pending=[])
    sizes = {}
    for part in dict.fromkeys(parts):
        meta = entries.get(PREFIX + part, {}).get('meta')
        size = meta.get('content_length') if isinstance(meta, dict) else None
        sizes[part] = size if type(size) is int and size > 0 else 0
    total = sum(sizes.values()) if all(sizes.values()) else None
    saved = {p: cached_bytes(directory, p, size) for p, size in sizes.items()}
    saved_total = sum(saved.values())
    last_update = None

    def progress(stage, offset):
        nonlocal last_update
        now = time.monotonic()
        if stage == '接收' and last_update is not None and now - last_update < 1:
            return
        last_update = now
        # 当前段尚未落盘时，即使收到一部分也不能把它算成可恢复的进度。
        stored = saved_total - saved[part] + offset
        remaining = f'{total - stored} B' if total is not None else '未知'
        print(f'[{index}/{len(sizes)}] {part} {stage} 偏移 {offset} B | '
              f'本次实收 {budget.downloaded} B | 已保存 {stored} B | '
              f'预计剩余 {remaining} | 重试 {budget.retries}', file=sys.stderr, flush=True)

    for index, (part, size) in enumerate(sizes.items(), 1):
        if not budget.remaining:
            report['pending'].append(part)
            progress('等待预算', saved[part])
            continue
        before, retries = budget.downloaded, budget.retries
        item = dict(part=part)
        stale = False
        try:
            entry = entries.get(PREFIX + part)
            if entry is None:
                raise ValueError('清单中没有此分片')
            stage = '校验通过'
            digest = download({'files': [entry]}, part, directory, 1, budget=budget, progress=progress)
            item.update(file=part.replace('/', '_'), sha256=digest, size=entry['meta']['content_length'])
            report['files'].append(item)
        except BudgetReached:
            stage = '预算用尽'
            report['pending'].append(part)
        except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError) as exc:
            item['error'] = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            if isinstance(exc, httpx.HTTPStatusError):
                item['status'] = exc.response.status_code
                if item['status'] == 412:
                    item['error'] = 'ETag 条件不满足，拒绝拼接'
            stale = isinstance(exc, SnapshotChanged) or item.get('status') == 412
            stage = '失败 ' + item['error']
            report['failures'].append(item)
        offset = 0 if stale else cached_bytes(directory, part, size)
        progress(stage, offset)
        saved_total += offset - saved[part]
        item.update(downloaded_bytes=budget.downloaded - before, retries=budget.retries - retries)
    report.update(downloaded_bytes=budget.downloaded, retries=budget.retries,
                  overrun_bytes=max(0, budget.downloaded - max_bytes))
    output = directory / 'snapshot-report.json'
    temp = output.with_suffix('.tmp')
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temp.replace(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('parts', nargs='+')
    parser.add_argument('--directory', type=Path, default=Path.cwd())
    parser.add_argument('--max-bytes', required=True, type=int)
    args = parser.parse_args()
    try:
        report = run(args.directory, args.parts, args.max_bytes)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False))
    return 1 if report['failures'] else 2 if report['pending'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
