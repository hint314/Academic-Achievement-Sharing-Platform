"""百万扩采。默认只核对本地交接单，执行模式每次最多推进一个检查点。"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request
import uuid

ROOT = Path(os.getenv('AASP_MILLION_RELEASE', ''))
CURRENT = Path(os.getenv('AASP_MILLION_CURRENT', ''))
CACHE = Path(os.getenv('AASP_MILLION_CACHE', ''))
HASHES = {
    'cloud_collect': '5f9eb61ef76befeaae47573aecee5acfc656971d1e1779c132b34d414e091cb5',
    'openalex_publish': 'c2c8a34ec7d6a44175b41c7d7cda94c790f7c0d3854b73d54a0f928621bf841a',
    'verify_cloud': '8a0e17a3249ea4fddb4b41e2606457734847676a5c28381c52916d992c6ea572',
    'fetch_snapshot': '05a1499fa120a16faad540e0b12ea42d3dc8950fab0735af4bd8bbba6ac0b3c1',
}
GATES = ('owner11', 'exclusive_window', 'backup_restorable', 'obs_ready',
         'manifest_checked', 'monitoring_ok', 'baseline_saved')


class PreflightError(ValueError):
    """仅用于允许显示给操作者的前置条件提示。"""


def require(ok, reason):
    if not ok:
        raise PreflightError(reason)


def window(d, now, writing):
    start, end = (datetime.fromisoformat(d[k]) for k in ('window_start', 'window_end'))
    require(start.tzinfo and end.tzinfo and start <= now < end, '不在批准的采集窗口内')
    remaining = (end - now).total_seconds() - (3600 if writing else 0)
    require(remaining > 0, '最后一小时只允许对账')
    return remaining


def plan(d, now):
    r = d.get('rds')
    require(isinstance(r, dict) and isinstance(r.get('instance'), str) and r['instance'].strip(), '缺少目标 RDS 空间概况')
    require(isinstance(r.get('at'), str) and r.get('total_gb') and r.get('free_gb') is not None,
            '缺少 RDS 实测时间、总容量或剩余空间')
    stamp = datetime.fromisoformat(r['at'])
    require(stamp.tzinfo and 0 <= (now - stamp).total_seconds() <= 900, '整盘读数须带时区且在过去 15 分钟内')
    require(isinstance(r.get('server_uuid'), str) and str(uuid.UUID(r['server_uuid'])) == r['server_uuid'],
            '缺少已核实的数据库实例标识')
    require(isinstance(r['schema'], str) and r['schema'].strip(), '缺少目标库名')
    total, free = r['total_gb'], r['free_gb']
    require(all(type(v) in (int, float) and math.isfinite(v) for v in (total, free))
            and 0 < free <= total and isinstance(r['auto_extend'], bool), '容量或自动扩容状态无效')
    start, n, done = d['before'], d['target'], d['verified']
    require(all(type(v) is int for v in (start, n, done)) and 500000 <= start < 1000000
            and 0 <= done < n <= 50000 - start % 50000, '批次超界或已完成')
    budget = max(10, total * .25) + (1000000 - start - done) * .000012
    require(free >= budget, f'剩余空间不足，至少需要 {budget:.3f} GB')
    for flag in GATES:
        require(d[flag] is True, '未确认 ' + flag)
    window(d, now, False)
    require(d['year'] == now.year and type(d['year']) is int, '规则年份变化，需重新核对')
    require(re.fullmatch(r'updated_date=[0-9]{4}-[0-9]{2}-[0-9]{2}/part_[0-9]+\.gz', d['part'])
            and re.fullmatch('[a-f0-9]{64}', d['sha256']), '分片或摘要无效')
    datetime.strptime(d['part'][13:23], '%Y-%m-%d')
    run = str(uuid.UUID(d['run'], version=4))
    require(run == d['run'], '需要规范的 UUID4')
    stop = min(n, done + (10000 if done else 1000))
    return stop, budget


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def inspect(c, d, bucket):
    from sqlalchemy import text
    with c.engine().connect() as db:
        db.exec_driver_sql('SET SESSION MAX_EXECUTION_TIME=10000')
        db.exec_driver_sql('SET SESSION information_schema_stats_expiry=0')
        db.exec_driver_sql('START TRANSACTION READ ONLY')
        require(tuple(db.exec_driver_sql("SELECT @@server_uuid, DATABASE()").one()) ==
                (d['rds']['server_uuid'], d['rds']['schema']),
                'RDS 实例身份与交接单不符')
        size = db.exec_driver_sql('select sum(data_length+index_length) from information_schema.tables '
                                  'where table_schema=database()').scalar_one()
        require(0 < size < 20 * 1024**3, '业务表空间异常')
        require(db.exec_driver_sql("SELECT IS_FREE_LOCK('aasp.openalex.bulk')").scalar_one() == 1,
                '批量采集锁被占用')
        require(db.exec_driver_sql("SELECT count(*) FROM data_source WHERE id=1 AND name='OpenAlex' "
                                   "AND enabled=1 AND license_status='APPROVED'").scalar_one() == 1,
                '来源未获准')
        conflict = db.execute(text(
            "SELECT count(*) FROM ingestion_task WHERE (run_id IS NULL OR run_id<>:run) AND "
            "(status IN ('RUNNING','PAUSED','PENDING','QUEUED') OR "
            "parameters->>'$.part'=:part OR parameters->>'$.sha256'=:sha256)"),
            {k: d[k] for k in ('run', 'part', 'sha256')}).scalar_one()
        require(not conflict, '并行任务或历史分片重复')
        row = db.execute(text("SELECT status,parameters,checkpoint FROM ingestion_task WHERE run_id=:run"),
                         {'run': d['run']}).first()
        if not row:
            return 0, None
        params = json.loads(row.parameters)
        require(all(params[k] == d[k] for k in ('part', 'target', 'year', 'sha256'))
                and params['bucket'] == bucket and params['rule_version'] == c.RULE
                and params['mode'] == 'snapshot-obs-v1', '批次参数漂移')
        return json.loads(row.checkpoint)['published'], row.status


def available(c, path, part, need, ticket):
    # 与线上相同的候选规则，同时跨查询块去重。不足时不启动写入。
    ids, dois, counts = set(), set(), Counter()
    year = c.now().year
    with gzip.open(path) as f, c.engine().connect() as db:
        db.exec_driver_sql('START TRANSACTION READ ONLY')
        chunk = []
        for line, raw in enumerate(f, 1):
            if line % 1000 == 1:
                window(ticket, datetime.now(timezone.utc), True)
            item, reason = c.candidate(raw, part, line, year)
            if not reason:
                chunk.append(item)
            if len(chunk) == 1000:
                c.unseen(db, c.tables(), 1, chunk, ids, dois, counts)
                if len(ids) >= need:
                    return True
                chunk.clear()
        if chunk:
            c.unseen(db, c.tables(), 1, chunk, ids, dois, counts)
    return len(ids) >= need


def health(expected):
    require(shutil.disk_usage(CACHE).free > 15 * 1024**3, 'ECS 可用空间不足')
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for endpoint, key, value in [('health', 'status', 'ok'), ('achievements?page_size=1', 'total', expected)]:
        with client.open('http://127.0.0.1:8080/api/' + endpoint, timeout=15) as response:
            require(json.load(response)[key] == value, '服务状态或公开总数偏离预期')


def advance(d, stop, published, status, call):
    done = d['verified']
    require(done <= published <= stop, '检查点超界')
    if published == stop:
        require(status == ('SUCCEEDED' if stop == d['target'] else 'PAUSED'), '须先核对终态')
    else:
        require(status in ('PAUSED', 'FAILED') or (status is None and published == 0),
                '旧任务未停止，禁止接管')
        call('cloud_collect', ['--part', d['part'], '--directory', str(CACHE), '--sha256',
                               d['sha256'], '--target', str(d['target']), '--until', str(stop)])
    call('verify_cloud', ['--expected', str(stop)])


def run_step(d, stop):
    require(all(p.is_absolute() for p in (ROOT, CURRENT, CACHE)), '未配置独立发布、当前版本或缓存绝对路径')
    require(d['rds']['instance'] == os.getenv('AASP_MILLION_INSTANCE'), '实例名称未确认')
    import fcntl
    require(CURRENT.resolve() == ROOT and CACHE.resolve() == CACHE, '部署或缓存路径变化')
    for name, expected in HASHES.items():
        require(digest(ROOT / 'scripts' / (name + '.py')) == expected, '脚本版本变化 ' + name)
    sys.path.insert(0, str(ROOT / 'scripts'))
    import cloud_collect as c
    bucket = os.environ['BUCKET']
    require(bucket and os.environ['DATABASE_URL'] and os.getuid() != 0, '请使用已配置的应用账号')
    path = CACHE / d['part'].replace('/', '_')
    os.umask(0o077)
    with (CACHE.parent / 'scale500' / 'lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not path.is_symlink() and path.is_file(), '未找到独立分片')
        files = json.loads((CACHE / 'manifest.json').read_bytes())['files']
        url = 's3://openalex/data/jsonl/works/' + d['part']
        require([e['meta']['content_length'] for e in files if e['url'] == url] == [path.stat().st_size]
                and digest(path) == d['sha256'], '清单、长度或摘要不符')
        base, done = d['before'], d['verified']
        marker = CACHE / f'{base + stop}.verified'
        require(not marker.exists(), '该步已完成，请勿重复执行')
        if base + done > 500000:
            previous = json.loads((CACHE / f'{base + done}.verified').read_bytes())
            if done:
                require(previous['run'] == d['run'] and previous['stop'] == done, '缺少前置验证')
            else:
                require(previous['complete'], '上个分片尚未对账')
        state = CACHE / f'{base}.plan'
        frozen = {k: d[k] for k in ('before', 'target', 'part', 'sha256', 'year', 'run')}
        frozen.update(bucket=bucket, server=d['rds']['server_uuid'], schema=d['rds']['schema'])
        published, status = inspect(c, d, bucket)
        health(base + published)
        if state.exists():
            require(json.loads(state.read_bytes()) == frozen, '禁止替换原计划')
        else:
            require(not done and status is None, '缺少原始计划')
            require(available(c, path, d['part'], d['target'], d), '分片去重后不足，缩小目标再预检')
            with state.open('x') as f:
                json.dump(frozen, f)
            require(inspect(c, d, bucket) == (published, status), '预检期间任务已变化')
            health(base + published)
        require(CURRENT.resolve() == ROOT, '预检期间部署发生变化')
        plan(d, datetime.now(timezone.utc))

        def call(name, args):
            timeout = window(d, datetime.now(timezone.utc), name == 'cloud_collect')
            log = CACHE / f"{d['run']}-{stop}-{name}-{uuid.uuid4()}.log"
            print('本次日志', log, flush=True)
            with log.open('xb') as output:
                subprocess.run([sys.executable, '-B', 'scripts/' + name + '.py',
                                '--run', d['run'], '--bucket', bucket, *args],
                               cwd=ROOT, check=True, timeout=timeout, stdout=output, stderr=subprocess.STDOUT)

        advance(d, stop, published, status, call)
        complete = stop == d['target']
        require(inspect(c, d, bucket) == (stop, 'SUCCEEDED' if complete else 'PAUSED'), '批次终态不符')
        health(base + stop)
        with marker.open('x') as f:
            json.dump(dict(run=d['run'], stop=stop, complete=complete,
                           at=datetime.now(timezone.utc).isoformat()), f)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('ticket', type=Path)
    parser.add_argument('--execute-one', metavar='UUID')
    args = parser.parse_args()
    try:
        d = json.loads(args.ticket.read_text(encoding='utf-8-sig'))
        stop, budget = plan(d, datetime.now(timezone.utc))
        print(f"单步目标 {d['before'] + stop}，最低剩余 {budget:.3f} GB")
        if args.execute_one is None:
            if window(d, datetime.now(timezone.utc), False) <= 3600:
                print('收尾时段，仅允许补验已提交的检查点')
            print('只检查了交接单，未连接云端')
            return 0
        require(args.execute_one == d['run'], '执行确认与批次不符')
        run_step(d, stop)
        print('本步对账成功，已停止')
        return 0
    except Exception as exc:
        # 底层连接异常可能含地址，终端只展示本脚本的校验信息和异常类型。
        print('BLOCKED', type(exc).__name__, str(exc) if isinstance(exc, PreflightError) else '', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
