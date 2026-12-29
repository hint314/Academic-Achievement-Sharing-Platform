"""候选服务专用入口。预热未通过时不启动 HTTP 监听。"""
from sqlalchemy import text

from . import db
from .main import app
from .search import snapshot_available
from .statistics import discovery_current


def warmup():
    tables = db.tables()
    with db.engine().connect().execution_options(isolation_level='REPEATABLE READ') as conn:
        if ('discovery_dimension' not in tables or not snapshot_available(conn, tables)
                or not discovery_current(conn, tables)):
            raise RuntimeError('检索或统计快照尚未就绪')
        expected = conn.scalar(text('SELECT SUM(n) FROM discovery_dimension'))
        # 只读主索引，避免读计数时走窄索引而未加载实际检索页。
        count, size = conn.execute(text(
            'SELECT /*+ MAX_EXECUTION_TIME(20000) */ COUNT(*), SUM(OCTET_LENGTH(terms)) '
            'FROM search_page FORCE INDEX (PRIMARY)'
        )).one()
        if not count or count != expected or not size:
            raise RuntimeError('检索投影为空或与统计快照不一致')


def create():
    warmup()
    return app
