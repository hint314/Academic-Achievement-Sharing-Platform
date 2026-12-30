"""从 OpenAlex 原始 JSONL 核对缺失摘要。只允许本地测试库，默认预览。"""
import argparse
import json
from pathlib import Path

from sqlalchemy import or_, select, update

from app import db, fulltext, quality
from app.collect import open_abstract
from app.main import public_condition


def backfill(records, apply=False):
    url = db.database_url()
    if (url.host != '127.0.0.1' or not (url.database or '').startswith('aasp_test_')
            or set(url.query) - {'charset'}):
        raise ValueError('仅允许本地隔离测试库')
    candidates = {}
    for item in records:
        if not isinstance(item, dict) or not isinstance(item.get('id'), str):
            continue
        summary = open_abstract(item)
        key = fulltext.identifier(item)
        if not summary or not key or not key.startswith('https://doi.org/') or not quality.valid_id(item['id'], 'openalex'):
            continue
        doi = key.removeprefix('https://doi.org/')
        value = (item['id'], summary)
        if candidates.setdefault(doi, value) != value:
            candidates[doi] = None
        if len(candidates) > 500:
            raise ValueError('请按最多 500 个 DOI 分批预览')
    t = db.tables()
    a = t['achievement']
    col = a.c
    eligible = (public_condition(t), col.achievement_type == 'paper', col.synthetic.is_(False),
                or_(col.abstract_text.is_(None), col.abstract_text == ''))
    rev = t['achievement_revision'].c
    count = 0
    with db.engine().begin() as conn:
        rows = conn.execute(select(col.id, col.canonical_key, col.version, col.type_details, rev.snapshot)
                            .where(*eligible, col.canonical_key.in_(list(candidates)),
                                   rev.achievement_id == col.id, rev.aggregate_version == col.version))
        for row in rows:
            match = candidates.get(row.canonical_key)
            identifiers = row.type_details.get('source_identifiers') if isinstance(row.type_details, dict) else None
            if not match or not isinstance(identifiers, list) or match[0] not in identifiers:
                continue
            if apply:
                result = conn.execute(update(a).where(*eligible, col.id == row.id, col.version == row.version)
                                      .values(abstract_text=match[1], version=col.version + 1))
                if not result.rowcount:
                    continue
                identity = dict(achievement_id=row.id, aggregate_version=row.version + 1)
                conn.execute(t['achievement_revision'].insert().values(
                    **identity, snapshot=dict(row.snapshot, abstract_text=match[1], abstract_source=match[0]),
                    reason='隔离库补齐开放摘要', rule_version='open-abstract-v1'))
                conn.execute(t['outbox_event'].insert().values(**identity, event_type='UPSERT'))
            count += 1
    return count


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    with args.file.open(encoding='utf-8-sig') as stream:
        print('已更新' if args.apply else '可更新', backfill((json.loads(line) for line in stream), args.apply))
