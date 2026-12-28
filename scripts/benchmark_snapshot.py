"""两套只读本地 API 交替测量，校验每页有序 ID、总数和响应内容。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError('本地接口发生重定向，已停止')


HOLDOUT = [
    {'q': 'biology'}, {'q': 'systems', 'page': 3}, {'q': 'patient'}, {'q': 'energy'},
    {'q': 'brain'}, {'q': 'climate'}, {'q': '数据'}, {'q': 'image', 'year': 2021},
    {'year': 2022, 'open_access': 'OPEN'}, {'year': 2018, 'sort': 'oldest'},
    {'field_id': [1472]}, {'page': 101}, {'page': 5888}, {'q': 'Kim Test'},
    {'q': 'gene'}, {'q': 'water'}, {'q': 'optical'}, {'q': 'power'},
    {'q': 'protein'}, {'q': 'solar'},
]


# 与上一轮开发词及 8 项快照回归分开，按每四条一批同时发起。
CONCURRENT = [
    {'q': 'Chen Test'}, {'q': 'Roy Test'}, {'q': 'Khan Test'}, {'q': 'Silva Test'},
    {'q': 'Brown Test', 'page': 5}, {'q': 'Smith Test', 'sort': 'oldest'},
    {'q': 'Lee Test'}, {'q': 'Yang Test', 'page': 22},
    {'q': 'spectrum'}, {'q': 'polymer'}, {'q': 'inference'}, {'q': 'design'},
    {'q': 'marine'}, {'q': 'soil'}, {'q': 'electronic'}, {'q': '计算'},
    {'q': 'control', 'year': 2022}, {'q': 'field', 'page': 6}, {'q': 'air'}, {'q': 'cluster'},
    {'year': 2017}, {'page': 8342}, {'q': 'genome'}, {'q': 'photon'},
]


def query(port, params):
    url = f'http://127.0.0.1:{port}/api/achievements?' + urlencode(params, doseq=True)
    opener = build_opener(ProxyHandler({}), LocalOnly())
    start = perf_counter()
    with opener.open(url, timeout=60) as response:
        body = response.read()
    ms = round((perf_counter() - start) * 1000, 2)
    page = json.loads(body)
    payload = json.dumps(page, sort_keys=True).encode()
    return ms, page['total'], [x['id'] for x in page['items']], sha256(payload).hexdigest()


def compare(ports, cases, workers, group):
    with ThreadPoolExecutor(workers) as pool:
        for offset in range(0, len(cases), workers):
            batch = cases[offset:offset + workers]
            pair = {}
            # 每批交换先后顺序，避免同一版本一直承担首次读盘。
            for port in (ports[::-1] if (offset // workers) % 2 else ports):
                pair[port] = list(pool.map(lambda case: query(port, case['params']), batch))
            for n, case in enumerate(batch):
                left, right = (pair[p][n] for p in ports)
                if left[1:] != right[1:] or ('ids' in case and
                        (left[1] != case['total'] or left[2] != case['ids'])):
                    raise ValueError(f'{group} 第 {offset+n+1} 项响应不一致')
                print(json.dumps(dict(group=group, case=offset+n+1, total=left[1],
                                      base_ms=left[0], candidate_ms=right[0], digest=left[3])), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('ports', nargs=2, type=int)
    parser.add_argument('--concurrent', action='store_true', help='独立的 4 并发对照')
    args = parser.parse_args()
    checks = json.loads(args.baseline.read_text(encoding='utf-8-sig'))
    if len(checks) != 8 or len(set(args.ports)) != 2 or not all(1024 <= p <= 65535 for p in args.ports):
        parser.error('需要 8 条基线及两个不同的本地端口')
    compare(args.ports, checks[:1], 1, 'first')
    if args.concurrent:
        compare(args.ports, [{'params': q} for q in CONCURRENT], 4, 'holdout')
    else:
        compare(args.ports, [{'params': q} for q in HOLDOUT], 1, 'serial')
    compare(args.ports, checks * 3, 4, 'parallel')
