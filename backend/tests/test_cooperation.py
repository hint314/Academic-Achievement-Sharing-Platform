"""合作图取样只依赖公开列表与详情，两次读取均须执行公开条件。"""
from sqlalchemy import select, update

from app import db
from test_public_chain import ingest, work_fixture


def test_sample_visibility(fresh_mysql, client, work):
    for i in range(4):
        assert ingest(dict(work, id=work['id'] + str(i), title=f'合作图取样 {i}')) == 'published'
    tables = db.tables()
    a = tables['achievement']
    with db.engine().begin() as conn:
        ids = conn.scalars(select(a.c.id).order_by(a.c.id)).all()
        conn.execute(update(a).where(a.c.id == ids[1]).values(merged_into_id=ids[0]))
        conn.execute(update(a).where(a.c.id == ids[2]).values(publication_status='DRAFT'))
        conn.execute(update(a).where(a.c.id == ids[3]).values(publication_status='REVIEW_REQUIRED'))

    url = '/api/achievements'
    params = dict(achievement_type='paper', sort='newest', page=1, page_size=20)
    assert [r['id'] for r in client.get(url, params=params).json()['items']] == [str(ids[0])]
    assert client.get(f'{url}/{ids[0]}').json()['authors'][0]['role'] == 'AUTHOR'
    for hidden in ids[1:]:
        assert client.get(f'{url}/{hidden}').status_code == 404

    # 列表返回后撤销来源许可，旧 ID 也不能继续用于生成边。
    with db.engine().begin() as conn:
        conn.execute(update(tables['data_source']).values(license_status='DENIED'))
    assert client.get(f'{url}/{ids[0]}').status_code == 404
    assert client.get(url, params=params).json()['items'] == []
