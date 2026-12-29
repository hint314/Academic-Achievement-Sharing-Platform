"""仅在停写的本机独立库构建公开学者计数和机构前二十名。"""
import os
from pathlib import Path

from sqlalchemy import delete, insert

from . import db
from .discovery import institution_query, public_authors
from .main import public_condition
from .statistics import _guarded_revision, dimension_counts


def refresh(conn, tables):
    if conn.get_isolation_level() != 'REPEATABLE READ':
        raise RuntimeError('构建发现页快照需要可重复读事务')
    revision = _guarded_revision(conn)
    if revision is None:
        raise RuntimeError('发现页版本保护不完整')
    state, people, rank = (tables[key] for key in ('discovery_state', 'discovery_scholar', 'discovery_rank'))
    dimensions = tables['discovery_dimension']
    for table in (state, people, rank, dimensions):
        conn.execute(delete(table))
    # 共用在线查询的计数和并列排名语义。整批提交，失败时不发布部分结果。
    conn.execute(insert(people).from_select(['id', 'name', 'n'], public_authors(tables, public_condition)))
    conn.execute(insert(rank).from_select(
        ['id', 'name', 'n', 'position', 'total'], institution_query(tables, public_condition, reader=conn)))
    conn.execute(insert(dimensions).from_select(
        ['achievement_type', 'year', 'primary_field_id', 'n'],
        dimension_counts(tables['achievement'], public_condition(tables))))
    conn.execute(insert(state).values(id=1, epoch=revision[0], changes=revision[1]))


if __name__ == '__main__':
    url = db.database_url()
    if (url.host, url.port, url.database, url.drivername) != (
        '127.0.0.1', 33077, 'aasp_search500_test', 'mysql+pymysql'
    ) or set(url.query) - {'charset'}:
        raise SystemExit('只允许连接本机独立实验库')
    expected = Path(os.environ['AASP_BENCH_DATADIR']).resolve(strict=True)
    with db.engine().execution_options(isolation_level='REPEATABLE READ').begin() as writer:
        if Path(writer.exec_driver_sql('SELECT @@datadir').scalar_one()).resolve() != expected:
            raise SystemExit('数据目录不匹配')
        refresh(writer, db.tables())
