"""从 OpenAlex 公共快照分段下载单个 gzip 分片。检查 ETag、字节范围、长度和 gzip CRC。"""
import argparse
import concurrent.futures
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time

import httpx

BASE = 'https://openalex.s3.us-east-1.amazonaws.com/data/jsonl/works/'
STEP = 4 * 1024 * 1024


def download(manifest, part, dest, workers):
    if not re.fullmatch(r'updated_date=\d{4}-\d{2}-\d{2}/part_\d+\.gz', part):
        raise ValueError('快照路径无效')
    entry = next(e for e in manifest['files'] if e['url'] == 's3://openalex/data/jsonl/works/' + part)
    size = entry['meta']['content_length']
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / part.replace('/', '_')
    temp = target.with_suffix('.partial')
    url = BASE + part
    with httpx.Client(timeout=45, headers={'User-Agent': 'AASP-course-project/1 (metadata only)'}) as client:
        head = client.head(url)
        head.raise_for_status()
        etag = head.headers['etag']
        if int(head.headers['content-length']) != size:
            raise ValueError('快照已变更')
        stamp = target.with_suffix('.etag')
        if stamp.exists() and stamp.read_text() != etag:
            raise ValueError('分片 ETag 变化，不能混合旧分片')
        stamp.write_text(etag)
        lock = threading.Lock()
        last = [0.0]

        def get(start):
            end = min(start + STEP, size) - 1
            for attempt in range(6):
                with lock:
                    time.sleep(max(0, last[0] + 2 - time.monotonic()))
                    last[0] = time.monotonic()
                try:
                    r = client.get(url, headers={'Range': f'bytes={start}-{end}', 'If-Match': etag})
                    if r.status_code in (429, 503):
                        time.sleep(max(10, int(r.headers.get('Retry-After', '10'))))
                    r.raise_for_status()
                    if (r.status_code != 206 or r.headers.get('etag') != etag
                            or r.headers.get('content-range') != f'bytes {start}-{end}/{size}'
                            or len(r.content) != end - start + 1):
                        raise ValueError('快照分段校验失败')
                    return r.content
                except httpx.HTTPError as exc:
                    if attempt == 5 or (isinstance(exc, httpx.HTTPStatusError)
                                        and exc.response.status_code in (403, 404, 412)):
                        raise
                    time.sleep(2 ** attempt)

        if not target.exists():
            with temp.open('ab') as out, concurrent.futures.ThreadPoolExecutor(workers) as pool:
                offset = out.tell()
                if offset != size and (offset > size or offset % STEP):
                    raise ValueError('本地缓存不是完整分段')
                # 限制等待写出的分段数，网络抖动时也不把整片读入内存。
                pending = {}
                for start in range(offset, size, STEP):
                    for pos in range(start, min(size, start + workers * STEP), STEP):
                        if pos not in pending:
                            pending[pos] = pool.submit(get, pos)
                    out.write(pending.pop(start).result())
                    out.flush()
                    os.fsync(out.fileno())
                    print('download', out.tell(), '/', size, flush=True)
    candidate = target if target.exists() else temp
    if candidate.stat().st_size != size:
        raise ValueError('文件大小不符')
    with gzip.open(candidate) as f:
        while f.read(STEP):
            pass
    if candidate == temp:
        temp.replace(target)
    with target.open('rb') as f:
        print(part, hashlib.file_digest(f, 'sha256').hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('part')
    parser.add_argument('--directory', type=Path, default=Path.cwd())
    parser.add_argument('--workers', type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    download(json.loads((args.directory / 'manifest.json').read_bytes()), args.part, args.directory, args.workers)
