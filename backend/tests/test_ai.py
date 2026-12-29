import json
from contextlib import contextmanager

import httpx
from sqlalchemy import text

from app import ai, db
from factories import create_account, csrf, login
from test_public_chain import ingest, work_fixture

SEARCH = '/api/me/ai/search'


def test_search_permissions_quota_and_validation(client, monkeypatch, fresh_mysql):
    payload = {'question': '近三年的图搜索论文'}
    assert client.post(SEARCH, json=payload).status_code == 401
    session = login(client, create_account())
    assert client.post(SEARCH, json=payload).status_code == 403
    client.headers.update(csrf(session))
    monkeypatch.delenv('DASHSCOPE_API_KEY', raising=False)
    assert client.post(SEARCH, json=payload).status_code == 503
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'fixture')
    monkeypatch.setitem(ai.LIMITS, 'USER', 2)
    values = dict(q='图搜索', source='OpenAlex', year_from=2020, year_to=2022, sort='relevance')

    def respond(url, headers, json, timeout):
        assert headers['Authorization'] == 'Bearer fixture'
        return httpx.Response(200, request=httpx.Request('POST', url),
                              json={'choices': [{'message': {'content': encode(values)}}]})

    encode = json.dumps
    monkeypatch.setattr(ai.httpx, 'post', respond)
    data = client.post(SEARCH, json=payload).json()
    assert data.get('q') == '图搜索' and data['source'] == '' and data['sort'] == 'newest', data
    values['sql'] = 'invalid'
    assert client.post(SEARCH, json=payload).status_code == 422
    assert client.post(SEARCH, json=payload).status_code == 429
    with db.engine().begin() as conn:
        assert conn.scalar(text('SELECT calls FROM ai_usage WHERE scope_id=0')) == 2


def test_reading_stream_visibility_and_cache(client, monkeypatch, fresh_mysql, work):
    assert ingest(work) == 'published'
    key = client.get('/api/achievements', params={'q':work['title']}).json()['items'][0]['id']
    path = '/api/me/ai/papers/' + key
    assert client.post(path).status_code == 401
    client.headers.update(csrf(login(client, create_account())))
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'fixture')
    calls = []

    @contextmanager
    def stream(*args, **kwargs):
        calls.append(kwargs['json']['messages'])
        yield httpx.Response(200, request=httpx.Request('POST', ai.URL),
                             text='data: {"choices":[{"delta":{"content":"解读"}}]}\n\n'
                             'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')

    monkeypatch.setattr(ai.httpx, 'stream', stream)
    first = client.post(path)
    assert first.headers['content-type'].startswith('text/event-stream')
    assert '"done": true' in first.text and '无摘要' in calls[0][0]['content']
    assert '"cached": true' in client.post(path).text and len(calls) == 1
    with db.engine().begin() as conn:
        conn.execute(text("UPDATE achievement SET abstract_text='New abstract' WHERE id=:id"), dict(id=key))
    assert '"done": true' in client.post(path).text and len(calls) == 2
    assert 'New abstract' in calls[-1][1]['content']
    with db.engine().begin() as conn:
        conn.execute(text("UPDATE data_source SET license_status='PENDING'"))
    assert client.post(path).status_code == 404


def test_truncated_stream_not_cached(monkeypatch):
    @contextmanager
    def truncated(*args, **kwargs):
        yield httpx.Response(200, request=httpx.Request('POST', ai.URL),
                             text='data: {"choices":[{"delta":{"content":"片段"}}]}\n\n')

    monkeypatch.setattr(ai.httpx, 'stream', truncated)
    events = list(ai.stream_reading({}, {}, {}, None))
    assert '"error"' in events[-1] and '"done"' not in ''.join(events)
