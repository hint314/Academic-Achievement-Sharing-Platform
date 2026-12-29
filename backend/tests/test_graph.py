from sqlalchemy import select, update

from app import db
from test_public_chain import ingest, work_fixture


def test_institution_graph(fresh_mysql, client, work):
    work['authorships'][0]['institutions'] = [
        {'id': 'https://openalex.org/I1234', 'display_name': 'First Lab'},
        {'id': 'https://openalex.org/I5678', 'display_name': 'Second Lab'},
    ]
    assert ingest(work) == 'published'
    t = db.tables()
    org, paper = t['institution'], t['achievement']
    with db.engine().begin() as conn:
        key = conn.scalar(select(org.c.id).where(org.c.name == 'First Lab'))
    url = f'/api/relations/institutions/{key}'
    assert client.get(url).status_code == 404
    with db.engine().begin() as conn:
        conn.execute(update(paper).where(paper.c.title == work['title']).values(synthetic=False))
    groups = client.get(url).json()['groups']
    assert [g['name'] for g in groups] == ['First Lab', 'Second Lab']
    assert groups[0]['works'] == groups[1]['works']
    assert [p['title'] for p in groups[0]['works']] == [work['title']]
    with db.engine().begin() as conn:
        conn.execute(update(org).where(org.c.name == 'Second Lab').values(active=False))
    assert client.get(url).json()['groups'] == [{'id': str(key), 'name': 'First Lab', 'works': []}]
