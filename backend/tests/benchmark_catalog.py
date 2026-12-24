"""显式运行 pytest -s tests/benchmark_catalog.py，仅在空白隔离库构造十万条模拟成果。"""
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from statistics import median
from time import perf_counter
from uuid import uuid4

from sqlalchemy import func, insert, select

from app import db
from app.collect import ensure_context

TERMS = ['information', 'network', 'learning', 'model', 'data']
SIZE = 100_000


def seed():
    assert db.database_url().database.startswith('aasp_test_')
    t = db.tables()
    with db.engine().begin() as conn:
        assert conn.scalar(select(func.count()).select_from(t['achievement'])) == 0
        actor, source = ensure_context(conn, t)
        task = conn.execute(insert(t['ingestion_task']).values(
            source_id=source, requested_by=actor, parameters={}, run_id=str(uuid4()))).inserted_primary_key[0]
        field = conn.execute(insert(t['research_field']).values(
            name='性能样本', code='BENCH', taxonomy_version='bench')).inserted_primary_key[0]
        conn.execute(insert(t['scholar']), [dict(id=i, name=f'研究者{i}') for i in range(1, 1001)])
        for start in range(1, SIZE+1, 1000):
            ids = range(start, start+1000)
            conn.execute(insert(t['achievement']), [dict(id=i, achievement_type='paper', year=2000+i%24,
                primary_field_id=field, type_details={}, publication_status='PUBLISHED', synthetic=True,
                title=f'{TERMS[i%5]} research sample {i}') for i in ids])
            conn.execute(insert(t['source_record']), [dict(id=i, source_id=source, task_id=task,
                external_id=f'bench-{i}', raw_object_key='bench', content_hash=f'{i:064x}',
                license_version='bench', rule_version='bench') for i in ids])
            conn.execute(insert(t['achievement_source']), [dict(achievement_id=i, source_record_id=i,
                match_method='BENCH') for i in ids])
            conn.execute(insert(t['achievement_scholar']), [dict(achievement_id=i, scholar_id=i%1000+1,
                relation_role='AUTHOR', raw_name=f'研究者{i%1000+1}', author_order=1) for i in ids])


def test_latency(fresh_mysql, client):
    seed()

    def query(term):
        start = perf_counter()
        response = client.get('/api/achievements', params=dict(q=term, page_size=10))
        elapsed = (perf_counter()-start)*1000
        result = response.json()
        assert response.status_code == 200 and result['total'] == SIZE//5 and len(result['items']) == 10
        return elapsed

    query(TERMS[0])
    for workers in (1, 2):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            values = sorted(pool.map(query, TERMS*4))
        print(dict(size=SIZE, concurrency=workers, samples=len(values), median_ms=round(median(values), 1),
                   p95_ms=round(values[ceil(.95*len(values))-1], 1), max_ms=round(max(values), 1)), flush=True)
