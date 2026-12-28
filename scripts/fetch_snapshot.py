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
import uuid
import zlib
from dataclasses import dataclass

import httpx

BASE = 'https://openalex.s3.us-east-1.amazonaws.com/data/jsonl/works/'
STEP = 4 * 1024 * 1024
PART = re.compile(r'updated_date=\d{4}-\d{2}-\d{2}/part_\d+\.gz')


@dataclass
class Budget:
    limit: int
    retries: int = 0
    downloaded: int = 0

    @property
    def remaining(self):
        return max(0, self.limit - self.downloaded)


class SnapshotChanged(ValueError):
    """缓存版本无法确认时，剩余量按整片重新估算。"""


class BudgetReached(Exception):
    pass


def retry_delay(exc, attempt):
    if attempt >= 5:
        return None
    if isinstance(exc, httpx.HTTPStatusError):
        response = exc.response
        if response.status_code not in (408, 429, 500, 502, 503, 504):
            return None
        if response.status_code in (429, 503):
            delay = response.headers.get('Retry-After', '')
            return max(10, 2 ** attempt, int(delay) if delay.isdecimal() else 0)
    return 2 ** attempt


def snapshot_head(client, url, budget):
    for attempt in range(6):
        if attempt and budget is not None:
            budget.retries += 1
        try:
            response = client.head(url)
            response.raise_for_status()
            return response
        except httpx.HTTPError as exc:
            delay = retry_delay(exc, attempt)
            if delay is None:
                raise
            time.sleep(delay)
    raise RuntimeError('快照元数据重试次数已耗尽')


class DigestReader:
    """让 gzip 读取压缩流时同步计算原始分片摘要。"""

    def __init__(self, source):
        self.source = source
        self.digest = hashlib.sha256()

    def read(self, size=-1):
        chunk = self.source.read(size)
        self.digest.update(chunk)
        return chunk


def quarantine(path):
    path.rename(path.with_suffix(f'.{uuid.uuid4().hex}.corrupt'))


def verify_gzip(candidate, size):
    if candidate.stat().st_size != size:
        quarantine(candidate)
        raise ValueError('文件大小不符，已隔离坏片')
    try:
        with candidate.open('rb') as source:
            reader = DigestReader(source)
            with gzip.GzipFile(fileobj=reader, mode='rb') as stream:
                if not stream.read(STEP):
                    raise ValueError('空的 gzip 分片')
                while stream.read(STEP):
                    pass
            return reader.digest.hexdigest()
    except (gzip.BadGzipFile, EOFError, zlib.error, ValueError) as exc:
        quarantine(candidate)
        raise ValueError('gzip 校验失败，已隔离坏片') from exc


def download(manifest, part, dest, workers, *, budget=None, progress=None):
    # 有预算时串行领取字节，避免在途任务超支。
    if budget is not None:
        workers = 1
    if not PART.fullmatch(part):
        raise ValueError('快照路径无效')
    entry = next((e for e in manifest['files'] if e['url'] == 's3://openalex/data/jsonl/works/' + part), None)
    if entry is None:
        raise ValueError('清单中没有此分片')
    size = entry['meta']['content_length']
    if type(size) is not int or size <= 0:
        raise ValueError('清单长度无效')
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / part.replace('/', '_')
    temp = target.with_suffix('.partial')
    url = BASE + part
    with httpx.Client(timeout=45, headers={'User-Agent': 'AASP-course-project/1 (metadata only)'}) as client:
        head = snapshot_head(client, url, budget)
        etag = head.headers.get('etag', '')
        length = head.headers.get('content-length', '')
        if not length.isdecimal() or int(length) != size:
            raise SnapshotChanged('快照长度缺失或已变更')
        stamp = target.with_suffix('.etag')
        if not re.fullmatch(r'"[^"]+"', etag):
            raise SnapshotChanged('分片缺少强 ETag')
        if not stamp.exists() and (target.exists() or temp.exists() and temp.stat().st_size):
            raise SnapshotChanged('本地缓存缺少 ETag')
        if stamp.exists() and stamp.read_text() != etag:
            raise SnapshotChanged('分片 ETag 变化，不能混合旧分片')
        if not stamp.exists():
            stamp.write_text(etag)
        lock = threading.Lock()
        last = [0.0]

        def get(start):
            for attempt in range(6):
                length = min(STEP, size - start)
                if budget is not None:
                    length = min(length, budget.remaining)
                    if not length:
                        raise BudgetReached
                    budget.retries += int(attempt > 0)
                    if attempt and progress:
                        progress('重试', start)
                end = start + length - 1
                with lock:
                    time.sleep(max(0, last[0] + 2 - time.monotonic()))
                    last[0] = time.monotonic()
                try:
                    headers = {'Range': f'bytes={start}-{end}', 'If-Match': etag,
                               'Accept-Encoding': 'identity'}
                    with client.stream('GET', url, headers=headers) as r:
                        r.raise_for_status()
                        if r.status_code != 206:
                            raise ValueError('服务器未返回分段响应 206')
                        if r.headers.get('etag') != etag:
                            raise SnapshotChanged('分段 ETag 变化或缺失，拒绝拼接')
                        if r.headers.get('content-range') != f'bytes {start}-{end}/{size}':
                            raise ValueError('Content-Range 与请求范围不符，拒绝拼接')
                        if (r.headers.get('content-encoding', 'identity') != 'identity'
                                or int(r.headers.get('content-length', length)) != length):
                            raise ValueError('快照分段校验失败')
                        data = bytearray()
                        for chunk in r.iter_bytes():
                            if budget is not None:
                                # 无长度声明的响应可能一次多送数据，先记录实收再拒收整段。
                                budget.downloaded += len(chunk)
                                if progress:
                                    progress('接收', start)
                            if len(data) + len(chunk) > length:
                                raise ValueError('响应超过分段长度')
                            data.extend(chunk)
                        if len(data) != length:
                            raise ValueError('快照分段长度不足')
                        return data
                except httpx.HTTPError as exc:
                    if budget is not None and not budget.remaining:
                        raise BudgetReached from exc
                    delay = retry_delay(exc, attempt)
                    if delay is None:
                        raise
                    time.sleep(delay)
            raise RuntimeError('快照分段重试次数已耗尽')

        if not target.exists():
            if temp.exists() and temp.stat().st_size > size:
                quarantine(temp)
                raise ValueError('本地缓存超过分片长度，已隔离坏片')
            with temp.open('ab') as out, concurrent.futures.ThreadPoolExecutor(workers) as pool:
                offset = out.tell()
                if progress:
                    progress('续传' if offset else '开始', offset)
                # 限制等待写出的分段数，网络抖动时也不把整片读入内存。
                pending = {}
                for start in range(offset, size, STEP):
                    for pos in range(start, min(size, start + workers * STEP), STEP):
                        if pos not in pending:
                            pending[pos] = pool.submit(get, pos)
                    out.write(pending.pop(start).result())
                    out.flush()
                    os.fsync(out.fileno())
                    if budget is None:
                        print('download', out.tell(), '/', size, flush=True)
                    elif progress:
                        progress('已保存', out.tell())
                    if budget is not None and out.tell() < size and not budget.remaining:
                        raise BudgetReached
    candidate = target if target.exists() else temp
    digest = verify_gzip(candidate, size)
    if candidate == temp:
        temp.replace(target)
    if budget is None:
        print(part, digest)
    return digest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('part')
    parser.add_argument('--directory', type=Path, default=Path.cwd())
    parser.add_argument('--workers', type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    download(json.loads((args.directory / 'manifest.json').read_bytes()), args.part, args.directory, args.workers)
