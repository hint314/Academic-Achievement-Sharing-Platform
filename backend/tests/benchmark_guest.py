"""仅在独立复原的本地库重放访客查询，使用同一数据对照实时查询与可选加速。"""
import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import db, discovery, main
from app.search import snapshot_available
from app.statistics import discovery_current


CASES = (
    'achievements?q=learning&page_size=10', 'achievements?year=2026&achievement_type=paper',
    'achievements', 'scholars?q=Li', 'scholars?q=Test&page=2', 'fields',
    'statistics', 'statistics', 'statistics/institutions', 'achievements?q=network&sort=relevance',
    'achievements?q=Lin%20Test', 'achievements?q=nothing997744',
)
ORDER = (3, 0, 8, 7, 4, 1, 10, 5, 9, 2, 11, 6)


def validate():
    url = db.database_url()
    if (url.drivername, url.host, url.port, url.database) != (
        'mysql+pymysql', '127.0.0.1', 33077, 'aasp_search500_test'
    ) or set(url.query) - {'charset'}:
        raise SystemExit('仅可调用本机独立快照库')
    expected = Path(os.environ['AASP_BENCH_DATADIR']).resolve(strict=True)
    with db.engine().connect().execution_options(isolation_level='REPEATABLE READ') as conn:
        if Path(conn.exec_driver_sql('SELECT @@datadir').scalar_one()).resolve() != expected:
            raise SystemExit('实验目录不符')
        tables = db.tables()
        if not snapshot_available(conn, tables) or not discovery_current(conn, tables):
            raise SystemExit('加速数据未就绪')
        if not conn.exec_driver_sql('SELECT 1 FROM discovery_scholar LIMIT 1').first():
            raise SystemExit('需补充隔离门户样本')
        if not conn.exec_driver_sql('SELECT 1 FROM discovery_rank LIMIT 1').first():
            raise SystemExit('需补充隔离机构样本')


def sample(case):
    with TestClient(main.app) as client:
        start = time.perf_counter()
        response = client.get('/api/' + case)
        elapsed = time.perf_counter() - start
    response.raise_for_status()
    data = response.json()
    if isinstance(data, dict):
        data.pop('generated_at', None)
    return elapsed, hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def run():
    validate()
    # 仅在此次独立进程隐藏可选表。恢复原函数后才启动并发请求。
    plain = dict(db.tables())
    for key in ('search_page', 'public_revision', 'discovery_state', 'discovery_dimension',
                'discovery_scholar', 'discovery_rank'):
        plain.pop(key)
    with patch.object(main, 'tables', return_value=plain), patch.object(discovery, 'tables', return_value=plain):
        baseline = [sample(case) for case in CASES]
    durations = []
    for case, (elapsed, expected) in zip(CASES, baseline):
        actual_time, actual = sample(case)
        if actual != expected:
            raise RuntimeError(f'串行响应不一致：{case}')
        print(case, round(elapsed, 4), round(actual_time, 4), flush=True)
    with ThreadPoolExecutor(max_workers=4) as executor:
        for _ in range(8):
            for start in range(0, len(ORDER), 4):
                indices = ORDER[start:start + 4]
                results = executor.map(sample, [CASES[i] for i in indices])
                for i, (elapsed, digest) in zip(indices, results):
                    if baseline[i][1] != digest:
                        raise RuntimeError(f'响应不一致：{CASES[i]}')
                    durations.append(elapsed)
    durations.sort()
    print('实时查询秒数', [round(item[0], 4) for item in baseline])
    print('一致请求数', len(durations), 'P95 秒', durations[ceil(.95 * len(durations)) - 1])


if __name__ == '__main__':
    run()
