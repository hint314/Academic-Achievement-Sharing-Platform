"""显式运行，使用独立库和冻结的本地 OpenAlex 题名词项标签。"""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from sqlalchemy import select

from app import db, collect


def test_title_precision(fresh_mysql, client, monkeypatch):
    monkeypatch.setenv('AASP_PAPER_MATCHING', '1')
    labels = json.loads(Path(__file__).with_name('p03_labels.json').read_text(encoding='utf8'))
    path = Path(os.environ['AASP_P03_ARCHIVE'])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == labels['sha256']
    with ZipFile(path) as archive:
        rows = [json.loads(line) for name in sorted(archive.namelist()) if name.endswith('/records.jsonl')
                for line in archive.read(name).splitlines()]
    assert len(rows) == len({r['id'] for r in rows}) == 500
    t, run = db.tables(), str(uuid4())
    with db.engine().begin() as conn:
        actor, source = collect.ensure_context(conn, t)
        task = conn.execute(t['ingestion_task'].insert().values(
            source_id=source, requested_by=actor, run_id=run, parameters={})).inserted_primary_key[0]
        for row in rows:
            collect.import_record(conn, t, row, task, run, source, actor)
        a = t['achievement']
        ids = {str(k): v['source_identifiers'][0].split('/')[-1]
               for k, v in conn.execute(select(a.c.id, a.c.type_details))}
    print('入库公开成果', len(ids))
    # 直接从原始署名按机构外部编号计数，不沿用接口聚合查询。
    counts = Counter()
    for row in rows:
        counts.update({org['id'] for author in row['authorships'] for org in author['institutions']})
    with db.engine().connect() as conn:
        org = t['institution']
        keys = dict(conn.execute(select(org.c.id, org.c.external_key)).all())
    assert set(keys.values()) == set(counts) and len(keys) == len(counts)
    ranking = client.get('/api/statistics/institutions').json()
    assert ranking['sample_size'] == len(rows)
    ordered = sorted(keys, key=lambda k: (-counts[keys[k]], k))[:20]
    assert [int(r['id']) for r in ranking['items']] == ordered
    for item in ranking['items']:
        n = counts[keys[int(item['id'])]]
        assert item['count'] == n and item['rank'] == 1 + sum(v > n for v in counts.values())
    print('机构数、去重关联数、榜首数量', len(keys), sum(counts.values()), max(counts.values()))
    expected = json.loads(Path(__file__).with_name('p03_results.json').read_text(encoding='utf8'))
    assert labels['queries'].keys() == expected.keys()
    assert len(ids) == 500
    hits = ranked_hits = 0
    ranked = {}
    assert len(labels['queries']) == 20
    for term, relevant in labels['queries'].items():
        result = client.get('/api/achievements', params=dict(q=term, page_size=10, sort='newest'))
        assert result.status_code == 200
        found = [ids[row['id']] for row in result.json()['items']]
        assert len(found) == len(set(found)) <= 10
        assert found == expected[term], f'{term} 排序变化，请重新标注本次结果'
        correct = len(set(found).intersection(relevant))
        hits += correct
        response = client.get('/api/achievements', params=dict(q=term, page_size=10, sort='relevance'))
        assert response.status_code == 200 and response.json()['total'] == result.json()['total']
        ranked[term] = [ids[row['id']] for row in response.json()['items']]
        assert len(ranked[term]) == len(set(ranked[term])) == len(found)
        ranked_hits += len(set(ranked[term]).intersection(relevant))
        print(term, correct, *found)
    print('Precision@10', hits / 200)
    print('相关性排序词项 Precision@10', ranked_hits / 200)
    print('需要新增人工判断', sum(len(set(ranked[q])-set(expected[q])) for q in ranked))
    assert ranked == json.loads(Path(__file__).with_name('p03_ranked.json').read_text(encoding='utf8'))
    assert hits >= 160 and ranked_hits >= 160
