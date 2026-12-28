"""独立百万回归库内调用 ASGI 接口，比较同一组请求的完整分页响应。"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from math import ceil
from time import perf_counter

from fastapi.testclient import TestClient

from prepare_million import local
from benchmark_snapshot import CONCURRENT
from app import db
from app.main import app

CASES = CONCURRENT[:4] + CONCURRENT[8:12] + [CONCURRENT[5], CONCURRENT[7], CONCURRENT[20], CONCURRENT[21]]


def request(client, params):
    start = perf_counter()
    res = client.get('/api/achievements', params=params)
    res.raise_for_status()
    ms = round((perf_counter() - start) * 1000, 2)
    page = res.json()
    return ms, page['total'], sha256(json.dumps(page, sort_keys=True).encode()).hexdigest()


def queries(client, cases):
    rows = []
    with ThreadPoolExecutor(4) as pool:
        for i in range(0, len(cases), 4):
            group = list(pool.map(lambda params: request(client, params), cases[i:i + 4]))
            print('批次毫秒', [r[0] for r in group], flush=True)
            rows.extend(group)
    times = sorted(r[0] for r in rows)
    print('P50/P95/max', times[ceil(len(rows)*.5)-1], times[ceil(len(rows)*.95)-1], times[-1], flush=True)
    return [row[1:] for row in rows]


def stats(client):
    start = perf_counter()
    response = client.get('/api/statistics')
    response.raise_for_status()
    result = response.json()
    result.pop('generated_at', None)
    print('统计', result['total'], round(perf_counter()-start, 3), flush=True)
    return result


def install(name):
    with db.engine().connect() as conn:
        for statement in (db.ROOT / name).read_text(encoding='utf8').split(';'):
            if statement.strip():
                conn.exec_driver_sql(statement)
        conn.commit()
    db.tables.cache_clear()
    print('已安装', name, flush=True)


def run():
    local().dispose()
    with db.engine().connect() as conn:
        if conn.exec_driver_sql('SELECT COUNT(*), SUM(synthetic) FROM achievement').one() != (1000000, 1000000):
            raise ValueError('只能使用百万模拟样本')
        if conn.exec_driver_sql('SELECT COUNT(*) FROM data_source WHERE enabled=1').scalar():
            raise ValueError('模拟来源必须禁用')
    with TestClient(app) as client:
        db.tables()
        baseline = queries(client, CASES)
        before = stats(client)
        if before['total'] != 1000000:
            raise RuntimeError('公开总数异常')
        for name in ('search_benchmark.sql', 'enable_search.sql', 'refresh_search.sql', 'enable_statistics_cache.sql'):
            install(name)
        with db.engine().connect() as conn:
            if conn.exec_driver_sql('SELECT usable FROM search_available').scalar() != 1:
                raise RuntimeError('检索未就绪')
        if queries(client, CASES) != baseline:
            raise RuntimeError('检索结果不一致')
        for _ in range(3):
            if stats(client) != before:
                raise RuntimeError('统计不一致')
        print('等价检查通过', flush=True)


if __name__ == '__main__':
    run()
