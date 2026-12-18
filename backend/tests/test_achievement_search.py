import pytest
from sqlalchemy import select, update

from app import db
from test_public_chain import ingest, work

pytestmark = pytest.mark.usefixtures('isolated_mysql_module')


def test_combined_search_filters_and_visibility(client, work):
    records = (
        ('图检索一', 2025, '计算机科学'),
        ('图检索二', 2025, '计算机科学'),
        ('图检索三', 2024, '计算机科学'),
        ('图检索四', 2025, '数学'),
        ('图检索五', 2025, '计算机科学'),
        ('图检索六', 2025, '计算机科学'),
    )
    for index, (title, year, topic) in enumerate(records):
        assert ingest(dict(
            work, id=work['id'] + str(index), title=title, publication_year=year,
            publication_date=f'{year}-01-01',
            primary_topic={
                'id': 'https://openalex.org/T10' if topic == '计算机科学' else 'https://openalex.org/T20',
                'display_name': topic,
            },
        )) == 'published'

    tables = db.tables()
    achievement = tables['achievement']
    with db.engine().begin() as connection:
        rows = connection.execute(
            select(achievement.c.title, achievement.c.id, achievement.c.primary_field_id)
        ).all()
        by_title = {row.title: row for row in rows}
        connection.execute(update(achievement).where(
            achievement.c.id == by_title['图检索五'].id
        ).values(achievement_type='patent'))
        connection.execute(update(achievement).where(
            achievement.c.id == by_title['图检索六'].id
        ).values(publication_status='WITHDRAWN'))

    computer_science = by_title['图检索一'].primary_field_id
    mathematics = by_title['图检索四'].primary_field_id
    path = '/api/achievements'
    query = {
        'q': '图检索', 'field_id': computer_science, 'achievement_type': 'paper',
        'year': 2025, 'open_access': 'OPEN', 'sort': 'oldest', 'page_size': 1,
    }
    for page, expected in enumerate(('图检索一', '图检索二'), start=1):
        response = client.get(path, params={**query, 'page': page})
        assert response.status_code == 200
        data = response.json()
        assert (data['total'], data['page'], data['page_size']) == (2, page, 1)
        assert [item['title'] for item in data['items']] == [expected]

    both_fields = client.get(path, params={
        **query, 'field_id': [computer_science, mathematics], 'page_size': 10,
    }).json()
    assert both_fields['total'] == 3
    assert [item['title'] for item in both_fields['items']] == ['图检索一', '图检索二', '图检索四']

    empty = client.get(path, params={**query, 'year': 2020})
    assert empty.status_code == 200
    assert empty.json() == {'items': [], 'total': 0, 'page': 1, 'page_size': 1}
    unknown = client.get(path, params={**query, 'field_id': 2**64 - 1})
    assert unknown.status_code == 200 and unknown.json()['total'] == 0

    source = tables['data_source']
    with db.engine().begin() as connection:
        connection.execute(update(source).where(source.c.name == 'OpenAlex').values(license_status='DENIED'))
    hidden = client.get(path, params=query).json()
    assert hidden['items'] == [] and hidden['total'] == 0


@pytest.mark.parametrize('field_id', ['', 'graph', 0, -1, 2**64])
def test_invalid_field_id(client, field_id):
    assert client.get('/api/achievements', params={'field_id': field_id}).status_code == 422
