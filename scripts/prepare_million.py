"""仅在专用本地脱敏检索库中构造同分布的百万规模回归样本。"""
import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url


def local():
    url = make_url(os.environ['DATABASE_URL'])
    if ((url.host, url.port, url.database, url.drivername) !=
            ('127.0.0.1', 33077, 'aasp_search500_test', 'mysql+pymysql') or url.query):
        raise ValueError('只允许本机专用快照库')
    engine = create_engine(url, hide_parameters=True)
    directory = Path(os.environ['AASP_BENCH_DATADIR']).resolve(strict=True)
    with engine.connect() as conn:
        if Path(conn.exec_driver_sql('SELECT @@datadir').scalar()).resolve() != directory:
            raise ValueError('数据目录不匹配')
    return engine


def prepare(engine):
    with engine.connect() as conn:
        sql = conn.exec_driver_sql
        if sql("SELECT COUNT(*), SUM(synthetic), MIN(id), MAX(id) FROM achievement").one() != (
                500000, 500000, 1, 500000):
            raise ValueError('必须新恢复脱敏快照')
        if sql("SELECT COUNT(*) FROM account_credential").scalar() or sql(
                "SELECT COUNT(*) FROM data_source WHERE enabled=1").scalar():
            raise ValueError('只允许无账号凭据且来源禁用的离线样本')
        if sql("SELECT COUNT(*),MAX(id) FROM source_record").one() != (500000, 500000):
            raise ValueError('来源数量或主键超出预期')
    statements = [
        """INSERT INTO achievement (id,achievement_type,title,year,primary_field_id,publication_status,
               open_access_status,published_at,updated_at,type_details,synthetic)
           SELECT id+500000,achievement_type,CONCAT('Sim ',LEFT(title,490)),year,primary_field_id,
               publication_status,open_access_status,published_at,updated_at,type_details,1
           FROM achievement WHERE id BETWEEN %s AND %s""",
        """INSERT INTO source_record (id,source_id,task_id,external_id,raw_object_key,
               content_hash,license_version,rule_version)
           SELECT id+500000,source_id,task_id,CONCAT('SIM',id),CONCAT('offline/sim/',id),
               SHA2(CONCAT('sim-',id),256),license_version,rule_version
           FROM source_record WHERE id BETWEEN %s AND %s""",
        """INSERT INTO achievement_source (achievement_id,source_record_id,match_method)
           SELECT achievement_id+500000,source_record_id+500000,match_method
           FROM achievement_source WHERE achievement_id BETWEEN %s AND %s""",
        """INSERT INTO achievement_scholar (achievement_id,scholar_id,author_order,relation_role,raw_name)
           SELECT achievement_id+500000,scholar_id,author_order,relation_role,raw_name
           FROM achievement_scholar WHERE achievement_id BETWEEN %s AND %s""",
    ]
    for start in range(1, 500001, 10000):
        with engine.begin() as conn:
            for stmt in statements:
                conn.exec_driver_sql(stmt, (start, start + 9999))
        if start % 100000 == 90001:
            print('已完成', start + 509999, flush=True)
    with engine.connect() as conn:
        if conn.exec_driver_sql("SELECT COUNT(*) FROM achievement_scholar").scalar() != 4052152:
            raise RuntimeError('署名总数异常')
        if conn.exec_driver_sql("SELECT COUNT(*) FROM achievement_source").scalar() != 1000000:
            raise RuntimeError('来源总数异常')


if __name__ == '__main__':
    prepare(local())
