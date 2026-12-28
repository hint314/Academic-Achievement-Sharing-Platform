"""仅在一次性离线模拟库中，用测试夹具和内存对象存储验证四并发读写。"""
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path
import sys
import time
import uuid

from fastapi.testclient import TestClient

from benchmark_million import app, db, local, queries, request
from benchmark_snapshot import CONCURRENT

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend' / 'tests'))
from test_cloud_collect import FakeClient, sample, bulk


def check(engine, total):
    with engine.connect() as conn:
        sql = conn.exec_driver_sql
        if sql('SELECT usable FROM search_available').scalar() != 1:
            raise RuntimeError('索引未就绪')
        if sql('SELECT COUNT(*) FROM search_page').scalar() != total:
            raise RuntimeError('数量不符')
        if sql('SELECT COUNT(*) FROM search_dirty').scalar():
            raise RuntimeError('增量有积压')


def run():
    engine = local()
    check(engine, 1000000)
    with engine.connect() as conn:
        sql = conn.exec_driver_sql
        if (sql('SELECT SUM(synthetic), COUNT(*) FROM achievement').one() != (1000000, 1000000)
                or sql('SELECT COUNT(*) FROM account_credential').scalar()
                or sql('SELECT id,name,enabled FROM data_source').all() != [(1, 'OpenAlex', 0)]):
            raise ValueError('只允许无凭据、来源禁用的百万模拟库')
    db.tables()
    # 新增记录不命中对照关键词，允许逐字节对比旧查询。
    cases = CONCURRENT[:16]
    with TestClient(app) as client, ThreadPoolExecutor(5) as pool:
        before = queries(client, cases)
        rows = []
        archive = bulk.Archive(FakeClient(), 'example')
        with engine.begin() as conn:
            conn.exec_driver_sql('UPDATE data_source SET enabled=1 WHERE id=1')
        try:
            for i in range(4):
                stream = [sample(n) for n in range(1000*i+1, 1000*i+1001)]
                params = dict(part='snapshot', year=2026, target=1000)
                start = time.perf_counter()
                pending = pool.submit(bulk.process, iter(stream), params, str(uuid.uuid4()), archive, 1000)
                batch = list(pool.map(lambda p: request(client, p), cases[i*4:i*4+4]))
                elapsed = time.perf_counter() - start
                point = pending.result()
                if point['published'] != 1000:
                    raise RuntimeError('模拟发布不完整')
                print('并发读取毫秒', [x[0] for x in batch], '读取结束秒', round(elapsed, 3), flush=True)
                rows.extend(batch)
                check(engine, 1000000 + (i+1)*1000)
        finally:
            with engine.begin() as conn:
                conn.exec_driver_sql('UPDATE data_source SET enabled=0 WHERE id=1')
        if before != [row[1:] for row in rows]:
            raise RuntimeError('读写并发期间响应不一致')
        if request(client, {'q': 'name7'})[1] < 4000:
            raise RuntimeError('新署名未检出')
        with engine.connect() as conn:
            actual = conn.exec_driver_sql("""
                SELECT COUNT(*) FROM search_page p JOIN search_projection v ON v.id=p.id
                WHERE p.id>1000000 AND p.year=v.year AND BINARY p.terms=BINARY LOWER(v.terms)
            """).scalar()
            if actual != 4000:
                raise RuntimeError('逐行对照失败')
        print('新增行', actual, '读写P95毫秒', sorted(r[0] for r in rows)[ceil(len(rows)*.95)-1])


if __name__ == '__main__':
    run()
