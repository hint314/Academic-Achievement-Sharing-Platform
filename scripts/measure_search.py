"""在部署主机本地对公开 API 做有界、只读的检索延迟抽样。"""
import argparse
import concurrent.futures
import json
import math
import statistics
import time
import urllib.request

API = 'http://127.0.0.1:8080/api/'
QUERIES = ['information', 'network', 'learning', 'model', 'data']


def read(path):
    start = time.perf_counter()
    with urllib.request.urlopen(API + path, timeout=45) as f:
        result = json.load(f)
    return result, round(1000 * (time.perf_counter() - start))


def benchmark(workers, repeats):
    def search(q):
        value, elapsed = read('achievements?q=' + q + '&page_size=10')
        if value['total'] < 1 or not value['items']:
            raise RuntimeError('检索结果为空')
        return q, value['total'], elapsed

    search('information')
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        samples = list(pool.map(search, QUERIES * repeats))
    latency = sorted(t for _, _, t in samples)
    return dict(concurrency=workers, n=len(samples), median=statistics.median(latency),
                p95=latency[math.ceil(len(samples) * .95) - 1], maximum=max(latency),
                results={q: count for q, count, _ in samples})


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--concurrency', type=int, choices=[1, 2], default=1)
    p.add_argument('--repeats', type=int, choices=range(1, 6), default=4)
    args = p.parse_args()
    print(json.dumps(benchmark(args.concurrency, args.repeats)))
