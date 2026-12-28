"""第三阶段检索对照。仅用 pytest 显式指定本文件，在临时库运行。"""
import subprocess
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

from sqlalchemy import insert, update

from app import db
from app.collect import ensure_context
from app.main import public_condition
from app.search import search_achievements

WORDS = ('information', 'network', 'learning', 'model', 'data', 'wang')
BASE = '5651b2b0b905b1e0b37a6e6a72e984e0c5298848'


def seed(conn, t):
    actor, source = ensure_context(conn, t)
    field_ids = [conn.execute(insert(t['research_field']).values(
        code=f'P07:{n}', name=f'Field {n}', taxonomy_version='p07-benchmark'
    )).inserted_primary_key[0] for n in range(2)]
    task = conn.execute(insert(t['ingestion_task']).values(
        source_id=source, requested_by=actor, run_id=str(uuid4()), status='SUCCEEDED', parameters={}
    )).inserted_primary_key[0]
    conn.execute(insert(t['scholar']), [dict(id=i, name=(
        f'{WORDS[i % 6]} researcher {i}' if i % 5 == 0 else f'other researcher {i}'
    )) for i in range(1, 12001)])
    for start in range(1, 12001, 1000):
        ids = range(start, start + 1000)
        conn.execute(insert(t['achievement']), [dict(
            id=i, achievement_type='patent' if i % 13 == 0 else 'paper',
            title=f'{WORDS[i % 6]} evidence' if i % 7 else f'other {i}',
            year=None if i % 101 == 0 else 2000 + i % 25,
            primary_field_id=field_ids[(i // 3) % 2], open_access_status='OPEN' if i % 2 else 'CLOSED',
            publication_status='WITHDRAWN' if i % 29 == 0 else 'PUBLISHED',
            type_details={'abstract': 'benchmark ' * 100}, synthetic=True,
        ) for i in ids])
        conn.execute(insert(t['source_record']), [dict(
            id=i, source_id=source, task_id=task, external_id=f'W{i}', raw_object_key=f'fixed/{i}',
            content_hash='0' * 64, license_version='fixed', rule_version='fixed',
        ) for i in ids])
        conn.execute(insert(t['achievement_source']), [dict(
            achievement_id=i, source_record_id=i, match_method='fixed'
        ) for i in ids])
        conn.execute(insert(t['achievement_scholar']), [dict(
            achievement_id=i, scholar_id=(i + delta) % 12000 + 1,
            relation_role='AUTHOR', raw_name='fixed', author_order=delta + 1,
        ) for i in ids for delta in (0, 1)])
    return field_ids, source


def test_phase3_search(fresh_mysql):
    # 固定仓库提交，避免把不断前进的 main 当作旧版。
    old = {}
    code = subprocess.check_output(
        ['git', 'show', BASE + ':backend/app/search.py'], cwd=Path(__file__).resolve().parents[2]
    )
    exec(compile(code, BASE + ':search.py', 'exec'), old)
    implementations = (old['search_achievements'], search_achievements)
    t = db.tables()
    with db.engine().begin() as conn:
        fields, source = seed(conn, t)

    def compare(q='network', page=1, samples=5, **filters):
        args = dict(q=q, page=page, page_size=10, sort='newest', year=None,
                    achievement_type=None, field_ids=None, open_access=None)
        args.update(filters)
        times = [[], []]
        for run in range(samples + 1):
            results = [None, None]
            for i in ((0, 1) if run % 2 == 0 else (1, 0)):
                start = perf_counter()
                rows, total = implementations[i](conn, t, public_condition(t), **args)
                if run:
                    times[i].append((perf_counter() - start) * 1000)
                results[i] = ([row.id for row in rows], total)
            assert results[0] == results[1], (args, results)
        ids, total = results[0]
        if samples:
            print(q, page, filters, total, ids, *[round(median(x), 2) for x in times])
        return ids, total

    with db.engine().begin() as conn:
        for page in (1, 4, 150):
            ids, total = compare(page=page)
            assert len(ids) == 10
        assert compare(page=999) == ([], total)
        assert compare('no-such-term') == ([], 0)
        assert compare('researcher 155')[1] > 0
        assert compare(achievement_type='paper', field_ids=[fields[0]], year=2020,
                       open_access='OPEN', sort='oldest')[1] > 0
        for word in WORDS:
            ordered, count = compare(word, page_size=12000, samples=0)
            pages = []
            for page in range(1, (count + 99) // 100 + 1):
                ids, size = compare(word, page=page, page_size=100, samples=0)
                assert size == count
                pages.extend(ids)
            assert pages == ordered and len(set(pages)) == count
            print(word, 'verified', count)
        conn.execute(update(t['data_source']).where(t['data_source'].c.id == source)
                     .values(license_status='DENIED'))
        assert compare() == ([], 0)
