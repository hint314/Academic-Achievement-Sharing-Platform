"""真实隔离库和模拟千问协议，禁止调用外部模型。"""
import json

import httpx
import pytest
from sqlalchemy import text

from app import ai, db
from factories import create_account, csrf, login
from test_public_chain import ingest, work_fixture

PATH = '/api/me/ai/assistant'


def tool(name, **args):
    return dict(tool_calls=[dict(type='function', function=dict(name=name, arguments=json.dumps(args)))])


@pytest.fixture
def ask(client, fresh_mysql, monkeypatch):
    session = login(client, create_account())
    client.headers.update(csrf(session))
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'fixture')
    queue = []

    def respond(url, headers, json, timeout):
        assert headers['Authorization'] == 'Bearer fixture'
        if 'tools' in json:
            assert {item['function']['name'] for item in json['tools']} == {'find','read','overview'}
        return httpx.Response(200, request=httpx.Request('POST', url), json={'choices':[{'message':queue.pop(0)}]})

    monkeypatch.setattr(ai.httpx, 'post', respond)

    def run(*messages, history=None, question='帮我找论文', **extra):
        queue.extend(messages)
        return client.post(PATH, json=dict(question=question, history=history or [], **extra))
    return run


def test_access(client, monkeypatch):
    data = dict(question='统计全站成果')
    assert client.post(PATH, json=data).status_code == 401
    session = login(client, create_account())
    assert client.post(PATH, json=data).status_code == 403
    monkeypatch.delenv('DASHSCOPE_API_KEY', raising=False)
    assert client.post(PATH, json=data, headers=csrf(session)).status_code == 503


def test_find_followup_and_revocation(ask, work):
    assert ingest(work) == 'published'
    with db.engine().begin() as conn:
        conn.execute(text("UPDATE achievement SET abstract_text='This is the original abstract.'"))
    plain = ask(tool('find', q=work['title'])).json()
    assert plain['sources'][0]['excerpt'] and not plain['limited']
    assert not plain['sources'][0]['note']
    note = dict(index=1, quote='original abstract', note='可追溯的解读')
    answer = ask(tool('find', q=work['title'], year=2025, explain=True), dict(content=json.dumps(dict(notes=[note])))).json()
    source, = answer['sources']
    assert source['title'] == work['title'] and source['synthetic']
    assert source['excerpt'] == note['quote'] and source['note'] == note['note']
    history = [dict(question='查论文', ids=['98765432', source['id']])]
    read = tool('read', index=2)
    note['index'] = 2
    for bad in [dict(note, quote='伪造内容'), dict(note, index=1), dict(note, note='https://fake.example')]:
        result = ask(read, dict(content=json.dumps(dict(notes=[bad]))), history=history).json()
        assert result['limited'] and result['sources'][0]['id'] == source['id']
        assert not result['sources'][0]['note']
    with db.engine().begin() as conn:
        conn.execute(text("UPDATE data_source SET license_status='PENDING'"))
    assert not ask(read, history=history).json()['sources']


def test_boundaries(ask):
    assert ask(tool('delete')).status_code == 422
    assert ask(tool('find', sql='invalid')).status_code == 422
    assert ask(tool('read', index=0)).status_code == 422
    assert ask(tool('read', index=3)).json()['sources'] == []
    assert ask(tool('find', q='unknown')).json()['sources'] == []
    assert '全站' in ask(tool('overview')).json()['message']
    assert ask(history=[dict(question='测试', ids=[])]*5).status_code == 422
    assert ask(history=[dict(question='测试', ids=['18446744073709551616'])]).status_code == 422


def test_quota_fallback(ask, work, monkeypatch):
    assert ingest(work) == 'published'
    with db.engine().begin() as conn:
        conn.execute(text("UPDATE achievement SET abstract_text='Original material'"))
    monkeypatch.setitem(ai.LIMITS, 'USER', 1)
    result = ask(tool('find', q=work['title'], explain=True)).json()
    assert result['limited'] and result['sources'][0]['excerpt'] == 'Original material'
    assert ask().status_code == 429

def test_missing_abstract(ask, work):
    assert ingest(work) == 'published'
    result = ask(tool('find', q='Fixture Researcher')).json()
    source, = result['sources']
    assert source['authors'] == ['Fixture Researcher']
    assert source['excerpt'] == source['note'] == ''
    assert result['limited'] is False


def test_malformed_and_ambiguous_calls(ask):
    assert ask(dict(content='ignored')).status_code == 422
    assert ask(dict(tool_calls=tool('overview')['tool_calls']*2)).status_code == 422
    assert ask(tool('find', year=3000)).status_code == 422
    assert ask(tool('find', q='missing', year='2019')).status_code == 422

def test_numbered_reference(ask, work):
    assert ingest(work) == 'published'
    with db.engine().begin() as conn:
        key = str(conn.scalar(text('SELECT id FROM achievement LIMIT 1')))
        conn.execute(text("UPDATE achievement SET abstract_text='Field site in Prague' WHERE id=:id"), dict(id=key))
    history = [dict(question='找论文', tool='find', ids=['981',key]),
               dict(question='读第二篇', tool='read', ids=[key]),
               dict(question='全站统计', tool='overview', ids=[])]
    note = dict(index=2, quote='in Prague', note='布拉格')
    for q in ['最早的第2篇写了什么', '倒数第3轮第二条在哪研究的', '检索结果第二项的地点']:
        result = ask(dict(content=json.dumps(dict(notes=[note]))), history=history, question=q).json()
        assert result['sources'][0]['note'] == '布拉格'
        assert result['sources'][0]['id'] == key
    for q in ['上一轮第一篇', '第六项', '第1篇和第2篇']:
        assert ask(question=q, history=history).status_code == 422
    assert ask(question='这篇方法是什么', history=history[:1]).status_code == 422


def test_compare(ask, work):
    for sample in [work, work_fixture.__wrapped__()]:
        assert ingest(sample) == 'published'
    with db.engine().begin() as conn:
        conn.execute(text("UPDATE achievement SET abstract_text='rain measurement'"))
        ids = [str(i) for i in conn.scalars(text("SELECT id FROM achievement ORDER BY id DESC"))]
    history = [dict(question='查询论文', ids=ids)]
    args = dict(mode='compare', history=history)
    assert ask(ids=ids[:1], **args).status_code == 422
    assert ask(ids=ids[:1]*2, **args).status_code == 422
    assert ask(ids=ids, mode='compare').status_code == 422
    notes = [dict(index=i, quote='rain measurement', note='测量降水') for i in (2, 1)]
    msg = dict(notes=notes, comparison='[1]和[2]均测量降水')
    answer = ask(dict(content=json.dumps(msg)), ids=ids, **args).json()
    assert [s['id'] for s in answer['sources']] == ids
    assert not answer['limited'] and msg['comparison'] in answer['message']
    notes[0]['note'] = '降水 666 毫米'
    answer = ask(dict(content=json.dumps(msg)), ids=ids, **args).json()
    assert answer['limited'] and not answer['sources'][1]['note']
    with db.engine().begin() as conn:
        conn.execute(text("UPDATE data_source SET license_status='PENDING'"))
    assert ask(ids=ids, **args).status_code == 422


XML = b"""<article><front><article-meta>
<article-id pub-id-type="doi">10.1234/demo</article-id>
<article-id pub-id-type="pmcid">PMC123</article-id>
<permissions><license href="https://creativecommons.org/licenses/by/4.0/"/></permissions>
</article-meta></front><body><sec><title>Results</title><p>The rainfall was 27 mm in May.</p>
<p>Contact abc@example.org for more information.</p></sec></body></article>"""


def test_body(ask, work, monkeypatch):
    from app import literature
    assert ingest(work) == 'published'
    with db.engine().begin() as conn:
        ids = [str(conn.scalar(text('SELECT id FROM achievement')))]
    args = dict(mode='fulltext', ids=ids, history=[dict(question='找论文', ids=ids)])
    assert ask(**args).json()['limited']
    with db.engine().begin() as conn:
        conn.execute(text("""UPDATE achievement SET synthetic=0,
                          type_details=JSON_OBJECT('doi','10.1234/demo')"""))
    monkeypatch.setattr(literature, 'article', lambda key: ('PMC123', XML))
    terms = dict(content='{"terms":"rainfall"}')
    note = dict(index=1, note='降雨量为27毫米')
    result = ask(terms, dict(content=json.dumps(dict(notes=[note]))), **args).json()
    src, = result['sources']
    assert not result['limited'] and src['location']=='Results · 正文第 1 段'
    assert src['pmcid']=='PMC123' and src['excerpt']=='The rainfall was 27 mm in May.'
    note['quote']='fabricated result'
    assert ask(terms, dict(content=json.dumps(dict(notes=[note]))), **args).json()['limited']


def test_license_and_identity():
    from app.literature import paragraphs
    assert len(paragraphs('10.1234/demo','PMC123',XML)) == 1
    for bad in [XML.replace(b'/by/',b'/by-nc/'), XML.replace(b'PMC123',b'PMC456'),
                XML.replace(b'demo',b'wrong'), b'<!ENTITY '+XML]:
        with pytest.raises(ValueError):
            paragraphs('10.1234/demo','PMC123',bad)


def test_quote_boundaries():
    from app.literature import supported
    from app.assistant import Note
    item = Note(index=1,quote='area 22 km²',note='面积22平方公里')
    assert supported(item,'Area 22 km 2') and item.quote=='Area 22 km 2'
    item.note='面积22平方公里，1999年'
    assert not supported(item,'Area 22 km 2. Data from 1999.')


def test_external_link_does_not_hide_other_sentences():
    from app.literature import clean_fragments, rank
    text = 'The basin covers 234 square kilometers. Source https://example.org. Rainfall increased.'
    parts = list(clean_fragments(text))
    assert parts == ['The basin covers 234 square kilometers.', 'Rainfall increased.']
    assert rank([('Study area', part) for part in reversed(parts)], 'basin area')[0][1] == parts[0]


def test_pdf_selection_and_limits(monkeypatch):
    from app import literature as lit
    from app.assistant import Ask
    import subprocess
    with pytest.raises(ValueError):
        Ask(question='搜索论文', pdf=True)
    monkeypatch.setattr(lit, 'lookup', lambda doi: ('PMC101', 'cc by-nc'))
    monkeypatch.setattr(lit.fulltext, 'fetch', lambda *args: pytest.fail('未授权不下载'))
    with pytest.raises(ValueError):
        lit.pdf_rows('10.1111/abc')
    monkeypatch.setattr(lit, 'lookup', lambda doi: ('PMC101', 'cc by'))
    monkeypatch.setattr(lit.fulltext, 'fetch', lambda *args: b'%PDF-1.7\n%%EOF')
    def worker(cmd, **kwargs):
        assert kwargs['timeout'] == 18 and 'DASHSCOPE_API_KEY' not in kwargs['env']
        pages = ['10.1111/abc', 'The catchment occupies 100 square kilometers.',
                 'Average snow cover is 27 percent.']
        return subprocess.CompletedProcess(cmd, 0, json.dumps(pages).encode())
    monkeypatch.setattr(lit.subprocess, 'run', worker)
    with pytest.raises(ValueError):
        lit.pdf_rows('10.1111/xyz')
    pmc, rows = lit.pdf_rows('10.1111/abc')
    assert pmc == 'PMC101' and [row[0] for row in rows] == ['PDF 第 2 页', 'PDF 第 3 页']


def test_multi_passage_verification(monkeypatch):
    from app import literature as lit
    from app.assistant import Answer, Evidence
    rows = [('PDF 第 2 页','The catchment occupies 100 square kilometers.'),
            ('PDF 第 3 页','Average snow cover is 27 percent.')]
    monkeypatch.setattr(lit, 'pdf_rows', lambda doi: ('PMC101', rows))
    notes = [dict(index=1, note='流域面积100平方公里'),
             dict(index=2, note='平均积雪覆盖率27%')]
    def run(summary):
        source = Evidence(id='1', title='资料', year=2024, synthetic=False, authors=[], excerpt='')
        result = Answer(tool='fulltext', message='', sources=[source])
        responses = iter([dict(terms='catchment occupies | snow cover'), dict(notes=notes,synthesis=summary)])
        lit.read(None,'请列出流域面积与积雪覆盖率',result,dict(doi='10.1111/abc'),
                 lambda *a, **kw: dict(content=json.dumps(next(responses))), True)
        return result
    result = run('流域面积100平方公里，积雪覆盖率27%')
    assert '综合判断' in result.message and result.sources[0].passages[0].location=='PDF 第 3 页'
    assert '999' not in run('面积999').message
    notes[1]['index'] = 1
    notes[1]['note'] = '流域占100平方公里'
    assert run('重复').limited
    notes[1]['index'] = 15
    bad = run('无法支持')
    assert bad.limited and not bad.sources[0].passages and not bad.sources[0].note
