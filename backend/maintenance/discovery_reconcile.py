"""对已有的发现页缓存做差量校正。默认只读，提交须指定精确版本。"""
import argparse
from contextlib import contextmanager

from sqlalchemy import String, delete, insert, select, text, update

from app import db
from app.discovery import institution_query, public_authors
from app.main import public_condition
from app.statistics import _guarded_revision, dimension_counts

MAX_ROWS = 1000


def state_of(conn, tables, lock=False):
    state = tables['discovery_state']
    query = select(state.c.epoch, state.c.changes).where(state.c.id == 1)
    if lock:
        query = query.with_for_update(nowait=True)
    row = conn.execute(query).one()
    rev = _guarded_revision(conn)
    if not rev or row.epoch != rev[0] or row.changes > rev[1]:
        raise RuntimeError('保护视图失效、代次变化或版本倒退')
    return (int(row.epoch), int(row.changes), rev[1])


@contextmanager
def reader(engine):
    with engine.connect().execution_options(isolation_level='REPEATABLE READ') as conn:
        conn.exec_driver_sql('SET SESSION MAX_EXECUTION_TIME=180000')
        conn.exec_driver_sql('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY')
        try:
            yield conn
        finally:
            conn.rollback()
            conn.invalidate()


def difference(old, new, width, budget):
    # 两个有序游标按业务键归并，内存只保留差异；维度中的 NULL 排在数值之前。
    def key(row):
        return tuple(-1 if v is None else v for v in row[:width])

    before, after = iter(old), iter(new)
    a, b = next(before, None), next(after, None)
    remove, add = [], []
    total = 0
    previous_a = previous_b = None
    while a is not None or b is not None:
        ka = key(a) if a is not None else None
        kb = key(b) if b is not None else None
        changed = ka != kb or tuple(a[:-1]) != tuple(b)
        if b is None or (a is not None and ka <= kb):
            if previous_a is not None and ka <= previous_a:
                raise RuntimeError('旧快照键重复或无序')
            previous_a = ka
            if changed:
                remove.append(a[-1])
            a = next(before, None)
        if ka is None or (kb is not None and kb <= ka):
            if previous_b is not None and kb <= previous_b:
                raise RuntimeError('新快照键重复或无序')
            previous_b = kb
            if changed:
                add.append(tuple(b))
            total += 1
            b = next(after, None)
        if len(remove) + len(add) > budget:
            raise RuntimeError('超过在线修复行数上限')
    return remove, add, total


def calculate(source, cache, t):
    work = t['achievement']
    specs = [
        ('discovery_dimension', ('achievement_type', 'year', 'primary_field_id', 'n'), 3,
         dimension_counts(work, public_condition(t, reader=source))),
        ('discovery_rank', ('id', 'name', 'n', 'position', 'total'), 1,
         institution_query(t, public_condition, reader=source)),
        ('discovery_scholar', ('id', 'name', 'n'), 1,
         public_authors(t, public_condition, reader=source)),
    ]
    plan = []
    budget = MAX_ROWS
    for name, names, width, query in specs:
        table = t[name]
        columns = [table.c[k] for k in names]
        old = select(*columns, table.c.id.label('row_key')).order_by(*columns[:width])
        keys = list(query.selected_columns)[:width]
        # 成果表为枚举，缓存为字符串。按文字统一排序后再归并。
        if name == 'discovery_dimension':
            keys[0] = keys[0].cast(String(32))
        new = query.order_by(None).order_by(*keys)
        opts = {'yield_per': 4096}
        with source.execute(new, execution_options=opts) as fresh, cache.execute(
                old, execution_options=opts) as saved:
            remove, add, count = difference(saved, fresh, width, budget)
        if not count:
            raise RuntimeError('拒绝发布空快照')
        print(name, 'rows', count, 'remove', len(remove), 'insert', len(add), flush=True)
        budget -= len(remove) + len(add)
        plan.append((table, remove, [dict(zip(names, row)) for row in add]))
    return plan


def publish(conn, t, version, plan):
    if state_of(conn, t, lock=True) != version:
        raise RuntimeError('提交前版本变化')
    for table, remove, add in plan:
        if remove:
            result = conn.execute(delete(table).where(table.c.id.in_(remove)))
            if result.rowcount != len(remove):
                raise RuntimeError('缓存行数冲突')
        if add:
            conn.execute(insert(table), add)
    if state_of(conn, t) != version:
        raise RuntimeError('写入期间版本变化')
    state = t['discovery_state']
    conn.execute(update(state).where(state.c.id == 1).values(changes=version[2]))


def reconcile(engine, tables, expected=None):
    with engine.connect().execution_options(isolation_level='READ COMMITTED') as gate:
        try:
            if gate.scalar(text("SELECT GET_LOCK('aasp_discovery_reconcile',0)")) != 1:
                raise RuntimeError('已有刷新任务')
            gate.exec_driver_sql('SET SESSION innodb_lock_wait_timeout=2')
            version = state_of(gate, tables)
            if expected is not None and version != expected:
                raise RuntimeError('未批准此版本')
            print('epoch / cached / live', version, flush=True)
            if version[1] == version[2]:
                return
            gate.commit()
            with reader(engine) as source, reader(engine) as cache:
                if any(state_of(c, tables) != version for c in (source, cache)):
                    raise RuntimeError('取数前版本变化')
                plan = calculate(source, cache, tables)
            with gate.begin():
                if expected is None:
                    if state_of(gate, tables) != version:
                        raise RuntimeError('预检期间版本变化')
                    print('只读预检通过')
                    return
                publish(gate, tables, version, plan)
            print('事务已提交')
        finally:
            gate.rollback()
            gate.invalidate()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', nargs=3, type=int, metavar=('EPOCH','CACHED','LIVE'))
    args = parser.parse_args()
    reconcile(db.engine(), db.tables(), tuple(args.apply) if args.apply else None)
