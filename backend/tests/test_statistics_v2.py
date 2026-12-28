"""独立库验证同日命中、同量变化和许可撤销。"""
from time import perf_counter

from sqlalchemy import event, func, select, update

from app import db
from test_public_chain import ingest, work_fixture


def test_snapshot_reuse_and_invalidation(fresh_mysql, client, work):
    t = db.tables()
    snapshot = t['statistics_snapshot']
    queries = []

    def record(conn, cursor, statement, parameters, context, executemany):
        if 'GROUP BY' in statement.upper() and 'achievement_type' in statement:
            queries.append(statement)

    def read(label, expected_groups, expected_snapshots):
        queries.clear()
        start = perf_counter()
        response = client.get('/api/statistics')
        print(f'{label}: {(perf_counter() - start) * 1000:.2f} ms')
        assert response.status_code == 200
        assert len(queries) == expected_groups
        with db.engine().connect() as conn:
            assert conn.scalar(select(func.count()).select_from(snapshot)) == expected_snapshots
        return response.json()

    event.listen(db.engine(), 'before_cursor_execute', record)
    try:
        assert read('空库', 1, 1)['total'] == 0
        assert read('空库复用', 0, 1)['by_field'] == []
        assert ingest(work) == 'published'
        data = read('首次有数据', 1, 2)
        assert data['total'] == 1
        assert read('复用', 0, 2)['by_field'] == data['by_field']
        with db.engine().begin() as conn:
            conn.execute(update(t['achievement']).values(year=2020))
        assert read('同量改年', 1, 3)['by_year'] == [{'year': 2020, 'count': 1}]
        with db.engine().begin() as conn:
            conn.execute(update(t['research_field']).values(name='新领域'))
        assert read('领域更名', 1, 4)['by_field'][0]['label'] == '新领域'
        with db.engine().begin() as conn:
            conn.execute(update(t['data_source']).values(license_status='DENIED'))
        empty = read('撤权', 1, 5)
        assert empty['total'] == 0 and empty['by_type'] == {}
        assert empty['by_field'] == empty['by_year'] == []
        assert read('撤权后复用', 0, 5)['total'] == 0
    finally:
        event.remove(db.engine(), 'before_cursor_execute', record)


def test_large_snapshot(fresh_mysql, client, work):
    """用隔离库中的一条样例生成一万条来源与成果一一对应的模拟记录。"""
    assert ingest(work) == 'published'
    with db.engine().begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO source_record
              (source_id, task_id, external_id, raw_object_key, content_hash, license_version, rule_version)
            SELECT source_id, task_id, CONCAT('sample-', n), raw_object_key, content_hash,
                   license_version, rule_version
            FROM source_record CROSS JOIN JSON_TABLE(
                %s, '$[*]' COLUMNS (n FOR ORDINALITY)
            ) numbers
        """, ('[' + ','.join(['0'] * 9999) + ']',))
        conn.exec_driver_sql("""
            INSERT INTO achievement
              (id, title, achievement_type, year, primary_field_id, publication_status, type_details, synthetic)
            SELECT r.id, CONCAT('模拟成果', r.id), 'paper', 2000 + MOD(r.id, 25),
                   a.primary_field_id, 'PUBLISHED', JSON_OBJECT(), TRUE
            FROM source_record r CROSS JOIN achievement a WHERE r.external_id LIKE 'sample-%%'
        """)
        conn.exec_driver_sql("""
            INSERT INTO achievement_source (achievement_id, source_record_id, match_method)
            SELECT id, id, 'sample' FROM source_record WHERE external_id LIKE 'sample-%%'
        """)
    for label in ('首次', '复用'):
        start = perf_counter()
        data = client.get('/api/statistics').json()
        print(f'一万条{label}: {(perf_counter() - start) * 1000:.2f} ms')
        assert data['total'] == sum(row['count'] for row in data['by_year']) == 10000
    with db.engine().begin() as conn:
        conn.execute(update(db.tables()['data_source']).values(license_status='DENIED'))
    assert client.get('/api/statistics').json()['total'] == 0
