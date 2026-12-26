"""内存存证与临时 MySQL 验证批量写入和检索联动。"""
import uuid

import pytest
from sqlalchemy import event

from app import db
from test_cloud_collect import FakeClient, invoke, sample
from test_search_snapshot import apply, ready


def test_batch_resume_with_projection_failure(fresh_mysql, client):
    apply('enable_search.sql')
    apply('refresh_search.sql')
    archive, run = FakeClient(), str(uuid.uuid4())
    stream = [sample(i) for i in (1, 2, 1, 3, 4)]
    assert invoke(archive, stream, run, 4, 2)['published'] == 2
    assert ready()
    assert client.get('/api/achievements', params={'q': 'name7'}).json()['total'] == 2

    def reject(conn, cursor, statement, parameters, context, executemany):
        if 'INSERT INTO search_page' in statement:
            raise RuntimeError('注入投影写入故障')

    event.listen(db.engine(), 'before_cursor_execute', reject)
    try:
        with pytest.raises(RuntimeError, match='投影写入故障'):
            invoke(archive, stream, run, 4, 4)
    finally:
        event.remove(db.engine(), 'before_cursor_execute', reject)
    with db.engine().connect() as conn:
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM achievement").scalar() == 2
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM search_page").scalar() == 2
        assert conn.exec_driver_sql("SELECT status,checkpoint->>'$.published' FROM ingestion_task").one() == ('FAILED','2')
    assert ready()
    assert invoke(archive, stream, run, 4, 4)['published'] == 4
    assert invoke(archive, stream, run, 4, 4)['published'] == 4
    assert ready() and len(archive.data) == 2
    assert client.get('/api/achievements', params={'q': 'name7'}).json()['total'] == 4
    with db.engine().begin() as conn:
        conn.exec_driver_sql("UPDATE achievement SET title='Changed' WHERE id=1")
    assert not ready()
    assert invoke(archive, [sample(5)], str(uuid.uuid4()), 1, 1)['published'] == 1
    assert not ready()
    assert client.get('/api/achievements', params={'q': 'Changed'}).json()['total'] == 1


@pytest.mark.parametrize('fault', ['put', 'timeout', 'corrupt'])
def test_archive_failure_preserves_checkpoint(fresh_mysql, monkeypatch, fault):
    apply('enable_search.sql')
    apply('refresh_search.sql')
    archive, run = FakeClient(), str(uuid.uuid4())
    stream = [sample(i) for i in range(1, 5)]
    invoke(archive, stream, run, 4, 2)
    with monkeypatch.context() as m:
        def fail(*args):
            if fault == 'timeout':
                raise TimeoutError('上传超时')
            response = type('Response', (), {'status': 503})
            return response()
        if fault == 'corrupt':
            m.setattr(archive, 'corrupt', True)
        else:
            m.setattr(archive, 'putContent', fail)
        with pytest.raises((RuntimeError, TimeoutError, ValueError)):
            invoke(archive, stream, run, 4, 4)
    with db.engine().connect() as conn:
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM search_page").scalar() == 2
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM achievement").scalar() == 2
    assert invoke(archive, stream, run, 4, 4)['published'] == 4
    assert ready() and len(archive.data) == 2
