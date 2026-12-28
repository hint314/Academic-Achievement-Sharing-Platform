"""仅在安装独立增量检索表的库中处理变更，不启动后台任务。"""
from sqlalchemy import bindparam, delete, select, text


def _rebuild(conn, tables, ids):
    page, dirty = tables['search_page'], tables['search_dirty']
    conn.execute(delete(page).where(page.c.id.in_(ids)))
    # 用同一个视图重新计算可见性。已删除、合并或失去许可的成果不会重新写入。
    stmt = text("""
        INSERT INTO search_page (id, year, terms)
        SELECT /*+ SET_VAR(group_concat_max_len=16777215) */ id, year, terms
        FROM search_projection WHERE id IN :ids
    """).bindparams(bindparam('ids', expanding=True))
    conn.execute(stmt, {'ids': ids})
    if conn.exec_driver_sql('SELECT @@warning_count').scalar_one():
        raise RuntimeError('增量检索出现数据库警告，回滚以避免截断作者')
    conn.execute(delete(dirty).where(dirty.c.id.in_(ids)))


def index_new_record(conn, tables, achievement_id):
    index_new_records(conn, tables, [achievement_id])


def index_new_records(conn, tables, achievement_ids):
    # 仅处理本事务刚分配的主键。已有成果的修正交由独立短事务锁定队列后重算。
    if 'search_dirty' in tables:
        ids = list(achievement_ids)
        for offset in range(0, len(ids), 500):
            _rebuild(conn, tables, ids[offset:offset + 500])


def drain_batch(engine, tables, limit=100):
    if not 1 <= limit <= 500:
        raise ValueError('每批应为 1 至 500 条')
    dirty = tables['search_dirty']
    with engine.connect().execution_options(isolation_level='READ COMMITTED') as conn, conn.begin():
        # 先锁队列，再读已提交的业务数据，避免漏掉并发提交的同一成果变更。
        ids = conn.scalars(select(dirty.c.id).order_by(dirty.c.id)
                           .limit(limit).with_for_update(skip_locked=True)).all()
        if ids:
            _rebuild(conn, tables, ids)
        return len(ids)


if __name__ == '__main__':
    # 手动修复一次，避免在 API 或采集进程内常驻轮询。
    import os
    from pathlib import Path
    from . import db

    url = db.database_url()
    if (url.host, url.port, url.database, url.drivername) != (
        '127.0.0.1', 33077, 'aasp_search_live_test', 'mysql+pymysql'
    ) or url.query:
        raise SystemExit('只允许直连本机独立增量实验库')
    directory = Path(os.environ['AASP_BENCH_DATADIR']).resolve(strict=True)
    with db.engine().connect() as check:
        if Path(check.exec_driver_sql('SELECT @@datadir').scalar_one()).resolve() != directory:
            raise SystemExit('实验数据目录不符')
    processed = drain_batch(db.engine(), db.tables())
    with db.engine().connect() as check:
        available = check.exec_driver_sql('SELECT usable FROM search_available').scalar_one()
    print(f'本批处理 {processed} 条，索引就绪标志 {available}')
