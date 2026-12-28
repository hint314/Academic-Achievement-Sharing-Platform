"""在可废弃的 50 万条本地快照中，用真实导入函数和回环 HTTP 做并发对照。"""
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

from sqlalchemy import create_engine, insert
from sqlalchemy.engine import make_url
import uvicorn

from benchmark_snapshot import CONCURRENT, query

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app import collect, db
from app.main import app


# 新增记录不命中固定关键词，年份不会挤入原有默认页。最后一批单独验证增长。
FRESH = [
    {'q': name + ' Test', 'page': page}
    for name, page in zip(('Lin', 'Lee', 'Chen', 'Brown', 'Kim', 'Smith', 'Yang', 'Roy'),
                          (12, 30, 108, 4, 18, 50, 31, 11))
] + [{'q': q} for q in ('lattice', 'dynamics', 'vector', 'optics', 'neural', 'robot',
                       'urban', 'vascular', 'ecology', 'battery', 'nitrogen', 'graph',
                       'interface', 'hybrid', 'prediction', 'rotation')]


def work(n):
    return {
        'id': f'https://openalex.org/W{8000000000000000+n}', 'title': f'ZzDeltaFlux {n}',
        'type': 'article', 'publication_year': 2001, 'publication_date': '2001-02-01',
        'doi': None, 'primary_topic': {'id': 'https://openalex.org/T99999877', 'display_name': 'Delta Lab'},
        'open_access': {'is_oa': True}, 'primary_location': {},
        'authorships': [{'author': {'id': f'https://openalex.org/A{9000000000000000+j}',
                                    'display_name': f'ZzFlux {j}'}, 'institutions': []}
                        for j in (1, 2, 3, 100+n)],
    }


def local_writer():
    read = db.database_url()
    write = make_url(os.environ['AASP_BENCH_WRITER'])
    directory = Path(os.environ['AASP_BENCH_DATADIR']).resolve(strict=True)
    if read.database != write.database or read.database not in ('aasp_search500_test', 'aasp_search_live_test'):
        raise ValueError('仅允许指定的本地快照测试库')
    for url in (read, write):
        if (url.host, url.port, url.drivername) != ('127.0.0.1', 33077, 'mysql+pymysql') or url.query:
            raise ValueError('必须是本机直连的实验库')
    writer = create_engine(write, hide_parameters=True)
    for engine in (writer, db.engine()):
        with engine.connect() as conn:
            if Path(conn.exec_driver_sql('SELECT @@datadir').scalar()).resolve() != directory:
                raise ValueError('数据目录不匹配')
    return writer


def run(port, writer, checks):
    tables = db.tables()
    with writer.begin() as conn:
        if conn.exec_driver_sql('SELECT COUNT(*) FROM achievement').scalar() != 500000:
            raise ValueError('需要新还原的 50 万条快照')
        if conn.exec_driver_sql('SELECT usable FROM search_available').scalar() != 1:
            raise ValueError('初始索引不可用')
        run_id = str(uuid.uuid4())
        task = conn.execute(insert(tables['ingestion_task']).values(
            source_id=1, requested_by=1, run_id=run_id, parameters={'local_benchmark': True}
        )).inserted_primary_key[0]
    if query(port, {})[1] != 500000:
        raise RuntimeError('启动检查失败')
    durations = []
    stop = threading.Event()

    def publish():
        for n in range(1, 3001):
            start = time.perf_counter()
            with writer.begin() as conn:
                status = collect.import_record(conn, tables, work(n), task, run_id, 1, 1, synthetic=True)
                if status != 'published':
                    raise RuntimeError(status)
            elapsed = time.perf_counter() - start
            durations.append(round(1000 * elapsed, 2))
            if stop.wait(max(0, .1 - elapsed)):
                return
        raise TimeoutError('达到写入上限')

    def sample(params):
        before = len(durations)
        ms, total, ids, digest = query(port, params)
        after = len(durations)
        if not params.get('q') and set(params) <= {'page'}:
            if not before <= total - 500000 <= after + 1:
                raise RuntimeError('默认页总数超出提交区间')
            digest = sha256(json.dumps(ids).encode()).hexdigest()
        return dict(ms=ms, total=total, digest=digest, ids=ids, before=before, after=after)

    start = time.perf_counter()
    with ThreadPoolExecutor(5) as pool:
        future = pool.submit(publish)
        try:
            while not durations:
                if future.done():
                    future.result()
                time.sleep(.01)
            for name, cases in [('mixed', CONCURRENT), ('fresh', FRESH),
                                ('replay', [x['params'] for x in checks] * 3)]:
                for i in range(0, len(cases), 4):
                    if future.done():
                        future.result()
                    first = len(durations)
                    rows = list(pool.map(sample, cases[i:i+4]))
                    if first == len(durations):
                        raise RuntimeError('本批没有并行提交')
                    with db.engine().connect() as conn:
                        usable = conn.exec_driver_sql('SELECT usable FROM search_available').scalar()
                    for j, row in enumerate(rows):
                        if name == 'replay':
                            ref = checks[(i+j) % 8]
                            fixed = 'q' in ref['params'] or 'field_id' in ref['params']
                            if row['ids'] != ref['ids'] or (fixed and row['total'] != ref['total']):
                                raise RuntimeError('快照结果变化')
                        row.pop('ids')
                        print(json.dumps(dict(group=name, case=i+j+1, usable=usable, **row)), flush=True)
            for key in ('ZzDeltaFlux', 'ZzFlux'):
                row = sample({'q': key})
                if not row['before'] <= row['total'] <= row['after'] + 1:
                    raise RuntimeError('新题名或作者未及时可见')
        finally:
            stop.set()
            future.result()
    seconds = time.perf_counter() - start
    for key in ('ZzDeltaFlux', 'ZzFlux'):
        if query(port, {'q': key})[1] != len(durations):
            raise RuntimeError('最终提交量与检索结果不一致')
    print(json.dumps(dict(seconds=seconds, writes=durations)), flush=True)


if __name__ == '__main__':
    checks = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig'))
    if len(checks) != 8:
        raise ValueError('需要快照的八条基线')
    writer = local_writer()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level='error', access_log=False))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        try:
            while not server.started:
                if not thread.is_alive():
                    raise RuntimeError('本地接口启动失败')
                time.sleep(.05)
            run(sock.getsockname()[1], writer, checks)
        finally:
            server.should_exit = True
            thread.join(10)
            writer.dispose()
            db.engine().dispose()
