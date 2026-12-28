import pytest
from sqlalchemy import delete, event, select, update

from app import db
from test_public_chain import ingest, work_fixture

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

    past_end = client.get(path, params={**query, 'page': 10000}).json()
    assert past_end == {'items': [], 'total': 2, 'page': 10000, 'page_size': 1}

    empty = client.get(path, params={**query, 'year': 2020})
    assert empty.status_code == 200
    assert empty.json() == {'items': [], 'total': 0, 'page': 1, 'page_size': 1}
    unknown = client.get(path, params={**query, 'field_id': 2**64 - 1})
    assert unknown.status_code == 200 and unknown.json()['total'] == 0

    source = tables['data_source']
    with db.engine().begin() as connection:
        connection.execute(update(source).where(source.c.name == 'OpenAlex').values(license_status='DENIED'))
    try:
        hidden = client.get(path, params=query).json()
        assert hidden['items'] == [] and hidden['total'] == 0
    finally:
        with db.engine().begin() as connection:
            connection.execute(update(source).where(source.c.name == 'OpenAlex').values(license_status='APPROVED'))


def test_author_literal_search_sorting_and_hidden_versions(client, work):
    # 同一作者有多条关联时，不得放大总数或让成果在相邻页重复。
    for index, year in enumerate((2023, 2025, 2025, 2024, 2024, 2024)):
        record = dict(work, id=work['id'] + str(index), title=f'p07边界样本 {index} %_标记',
                      publication_year=year, publication_date=f'{year}-01-01')
        record['authorships'] = [
            {'author': {'id': work['id'] + f'/author/{n}', 'display_name': 'p07同名作者'},
             'institutions': []} for n in (1, 2)
        ]
        assert ingest(record) == 'published'
    achievement = db.tables()['achievement']
    with db.engine().begin() as connection:
        ids = dict(connection.execute(select(achievement.c.title, achievement.c.id).where(
            achievement.c.title.startswith('p07边界样本'))).all())
        for index, status in ((3, 'DRAFT'), (4, 'REVIEW_REQUIRED')):
            connection.execute(update(achievement).where(
                achievement.c.id == ids[f'p07边界样本 {index} %_标记']).values(publication_status=status))
        connection.execute(update(achievement).where(
            achievement.c.id == ids['p07边界样本 5 %_标记']).values(merged_into_id=ids['p07边界样本 0 %_标记']))
        connection.execute(update(achievement).where(
            achievement.c.id == ids['p07边界样本 0 %_标记']).values(year=None))

    path = '/api/achievements'
    for sort in ('newest', 'oldest'):
        pages = [client.get(path, params={'q': ' p07同名作者 ', 'sort': sort,
                                         'page': page, 'page_size': 1}).json() for page in (1, 2, 3, 4)]
        assert [data['total'] for data in pages] == [3] * 4
        assert [data['items'][0]['year'] for data in pages[:3]] == [2025, 2025, None]
        assert len({data['items'][0]['id'] for data in pages[:3]}) == 3
        assert pages[3]['items'] == []
    literal = client.get(path, params={'q': '%_标记'}).json()
    assert literal['total'] == 3
    assert client.get(path, params={'q': "%' OR 1=1 --"}).json()['total'] == 0

    # 单条成果可同时命中标题和多个作者，另保留仅命中其中一条路径的成果。
    with db.engine().begin() as connection:
        connection.execute(update(achievement).where(
            achievement.c.id == ids['p07边界样本 1 %_标记']
        ).values(title='p07同名作者 双重命中'))
    title_only = dict(work, id=work['id'] + '6', title='p07同名作者 仅标题')
    assert ingest(title_only) == 'published'
    combined = client.get(path, params={'q': 'p07同名作者'}).json()
    assert combined['total'] == 4
    assert {item['title'] for item in combined['items']} == {
        'p07边界样本 0 %_标记', 'p07同名作者 双重命中', 'p07边界样本 2 %_标记', 'p07同名作者 仅标题',
    }


def test_year_order_preserves_matching_set(client, work):
    for year in (2023, 2025):
        assert ingest(dict(work, id=work['id'] + str(year), title=f'p07排序样本 {year}',
                           publication_year=year, publication_date=f'{year}-01-01')) == 'published'
    results = [client.get('/api/achievements', params={'q': 'p07排序样本', 'sort': order}).json()
               for order in ('newest', 'oldest')]
    assert [[row['year'] for row in data['items']] for data in results] == [[2025, 2023], [2023, 2025]]
    assert results[0]['total'] == results[1]['total'] == 2


@pytest.mark.parametrize('field_id', ['', 'graph', 0, -1, 2**64])
def test_invalid_field_id(client, field_id):
    assert client.get('/api/achievements', params={'field_id': field_id}).status_code == 422


def test_filtered_empty_page_reads_candidates_once(fresh_mysql, client, work):
    assert ingest(work) == 'published'
    reads = []

    def record(conn, cursor, statement, parameters, context, executemany):
        if 'keyword_hits' in statement:
            reads.append(statement)

    engine = db.engine()
    event.listen(engine, 'before_cursor_execute', record)
    try:
        page = client.get('/api/achievements', params={'q': work['title'], 'page': 2}).json()
    finally:
        event.remove(engine, 'before_cursor_execute', record)
    assert page['total'] == 1 and page['items'] == []
    assert len(reads) == 1


def test_search_requires_source_even_when_every_license_is_approved(fresh_mysql, client, work):
    assert ingest(work) == 'published'
    path = '/api/achievements'
    page = client.get(path).json()
    assert page['total'] == 1
    links = db.tables()['achievement_source']
    with db.engine().begin() as conn:
        conn.execute(delete(links).where(links.c.achievement_id == int(page['items'][0]['id'])))
    for params in ({}, {'q': work['title']}, {'page': 2}):
        result = client.get(path, params=params).json()
        assert result['total'] == 0 and result['items'] == []


def test_license_revoked_during_search(fresh_mysql, client, work):
    from app.main import public_condition

    assert ingest(work) == 'published'
    tables = db.tables()
    source = tables['data_source']
    with db.engine().connect().execution_options(isolation_level='REPEATABLE READ') as reader:
        visible = public_condition(tables, reader=reader)
        with db.engine().begin() as writer:
            writer.execute(update(source).where(source.c.name == 'OpenAlex').values(license_status='DENIED'))
        # 已开始的请求使用一致快照，之后的新请求必须读到撤销。
        assert reader.scalar(select(tables['achievement'].c.id).where(visible)) is not None
    for params in ({}, {'q': work['title']}):
        result = client.get('/api/achievements', params=params).json()
        assert result['total'] == 0 and result['items'] == []


def test_same_title_year_and_author_across_pages(fresh_mysql, client, work):
    for i in range(9):
        assert ingest(dict(work, id=work['id'] + str(i), title=f'样本{i}')) == 'published'
    a = db.tables()['achievement']
    with db.engine().begin() as conn:
        ids = conn.scalars(select(a.c.id).order_by(a.c.id)).all()
        # 保留一条只匹配作者的成果，其余同时命中标题和作者。
        conn.execute(update(a).where(a.c.id != ids[3]).values(title='Fixture 同名'))
        conn.execute(update(a).where(a.c.id == ids[5]).values(year=None))

    expected = [str(i) for i in ids if i != ids[5]] + [str(ids[5])]
    for sort in ('newest', 'oldest'):
        for page in range(1, 7):
            params = dict(q='Fixture', page=page, page_size=2, sort=sort)
            result = client.get('/api/achievements', params=params).json()
            assert result['total'] == len(expected)
            assert [item['id'] for item in result['items']] == expected[2 * page - 2:2 * page]
