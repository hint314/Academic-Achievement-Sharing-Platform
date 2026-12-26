"""显式运行，使用独立库和冻结的本地 OpenAlex 题名词项标签。"""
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
    expected = json.loads(Path(__file__).with_name('p03_results.json').read_text(encoding='utf8'))
    assert labels['queries'].keys() == expected.keys()
    assert len(ids) == 500
    hits = 0
    assert len(labels['queries']) == 20
    for term, relevant in labels['queries'].items():
        result = client.get('/api/achievements', params=dict(q=term, page_size=10, sort='newest'))
        assert result.status_code == 200
        found = [ids[row['id']] for row in result.json()['items']]
        assert len(found) == len(set(found)) <= 10
        assert found == expected[term], f'{term} 排序变化，请重新标注本次结果'
        correct = len(set(found).intersection(relevant))
        hits += correct
        print(term, correct, *found)
    print('Precision@10', hits / 200)
    assert hits >= 160
