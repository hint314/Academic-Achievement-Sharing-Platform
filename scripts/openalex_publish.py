"""OpenAlex 新增批次的事务写入。只接纳质量校验通过且没有已知身份冲突的论文。"""
from sqlalchemy import select

from app.matching import paper_keys
from app.search_delta import index_new_records
from app.collect import SOURCES, TAXONOMY_VERSION, now, open_abstract

RULE = SOURCES['openalex']['rule']


def add(db, table, rows):
    if rows:
        db.execute(table.insert(), rows)


def mapped(db, table, keys, key, value='id', *conditions):
    if not keys:
        return {}
    column = table.c[key]
    return dict(db.execute(select(column, table.c[value]).where(column.in_(list(keys)), *conditions)).all())


def unseen(db, t, source, candidates, batch_ids, batch_dois, dedup):
    """只查本轮新候选。已入库优先于批内，来源优先于 DOI，每条仅计一次。"""
    raw, papers = t['source_record'], t['achievement']
    ids = mapped(db, raw, {w['id'] for w, _ in candidates}, 'external_id', 'id',
                 raw.c.source_id == source)
    dois = paper_keys(db, papers, {w['doi'] for w, _ in candidates})
    result = []
    for w, payload in candidates:
        if w['id'] in ids:
            dedup['cross_batch_source'] += 1
        elif w['doi'] in dois:
            dedup['cross_batch_doi'] += 1
        elif w['id'] in batch_ids:
            dedup['within_batch_source'] += 1
        elif w['doi'] in batch_dois:
            dedup['within_batch_doi'] += 1
        else:
            result.append((w, payload))
            batch_ids.add(w['id'])
            batch_dois.add(w['doi'])
    return result


def field_ids(db, field, works):
    paths = []
    for work in works:
        topic = work['primary_topic']
        nodes = [topic[k] for k in ('domain', 'field', 'subfield')] + [topic]
        paths.append(list(zip(work['classification']['path'], nodes, strict=True)))
    codes = {code for path in paths for code, _ in path}
    version = field.c.taxonomy_version == TAXONOMY_VERSION
    known = mapped(db, field, codes, 'code', 'id', version)
    for level in range(4):
        rows = {}
        for path in paths:
            code, node = path[level]
            if code not in known:
                parent = known[path[level - 1][0]] if level else None
                rows.setdefault(code, dict(code=code, name=node['display_name'],
                                           taxonomy_version=TAXONOMY_VERSION, parent_id=parent))
        add(db, field, list(rows.values()))
        known.update(mapped(db, field, rows, 'code', 'id', version))
    return [known[path[-1][0]] for path in paths]


def scholar_ids(db, t, source, authors):
    """学者只有代理主键。每个简单多值 INSERT 单独取首 ID 并核验整段，禁止按姓名合并。"""
    identifiers, scholar = t['scholar_identifier'], t['scholar']
    known = mapped(db, identifiers, authors, 'external_id', 'scholar_id', identifiers.c.source_id == source)
    new = [(key, name) for key, name in authors.items() if key not in known]
    if not new:
        return known
    if db.exec_driver_sql('SELECT @@session.auto_increment_increment').scalar_one() != 1:
        raise RuntimeError('不支持非单位自增步长')
    for start in range(0, len(new), 500):
        chunk = new[start:start + 500]
        rows = [dict(name=name, source_names=[name]) for _, name in chunk]
        first = db.execute(scholar.insert().values(rows)).lastrowid
        pairs = [(first + i, name) for i, (_, name) in enumerate(chunk)]
        actual = db.execute(select(scholar.c.id, scholar.c.name).where(
            scholar.c.id.between(first, first + len(chunk) - 1)).order_by(scholar.c.id)).all()
        if actual != pairs:
            raise RuntimeError('学者主键核验失败')
        known.update({key: first + i for i, (key, _) in enumerate(chunk)})
    add(db, identifiers, [dict(source_id=source, external_id=k, scholar_id=known[k]) for k, _ in new])
    add(db, t['scholar_portal'], [dict(scholar_id=known[k]) for k, _ in new])
    return known


def contributions(db, t, source, works, paper_ids):
    authors, institutions = {}, {}
    for work in works:
        for a in work['authorships']:
            authors.setdefault(a['author']['id'], a['author']['display_name'])
            for org in a['institutions']:
                institutions.setdefault(org['id'], org)
    scholars = scholar_ids(db, t, source, authors)
    inst = t['institution']
    orgs = mapped(db, inst, institutions, 'external_key')
    new = [dict(name=v['display_name'], external_key=k, country_region=v['country_code'],
                institution_type=v['type']) for k, v in institutions.items() if k not in orgs]
    if new:
        add(db, inst, new)
        orgs.update(mapped(db, inst, [r['external_key'] for r in new], 'external_key'))
    links, affiliations = [], {}
    for w in works:
        pid = paper_ids[w['doi']]
        for i, a in enumerate(w['authorships'], 1):
            author = a['author']
            links.append(dict(achievement_id=pid, scholar_id=scholars[author['id']], relation_role='AUTHOR',
                              author_order=i, raw_name=author['display_name'],
                              is_corresponding_author=a['is_corresponding'],
                              evidence_source={'source': 'OpenAlex', 'author_id': author['id']}))
            affiliations[pid, i] = a['institutions']
    link = t['achievement_scholar']
    add(db, link, links)
    found = db.execute(select(link.c.achievement_id, link.c.author_order, link.c.id).where(
        link.c.achievement_id.in_(list(paper_ids.values())), link.c.relation_role == 'AUTHOR')).all()
    if len(found) != len(links):
        raise RuntimeError('作者关联数量异常')
    add(db, t['contribution_institution'], [
        dict(contribution_id=lid, institution_id=orgs[o['id']], original_name=o['display_name'])
        for pid, order, lid in found for o in affiliations[pid, order]])


def publish(db, t, context, batch, uri):
    actor, source, task, run = context
    works = [w for w, _ in batch]
    timestamp = now()
    raw, rev, papers = t['source_record'], t['source_record_revision'], t['achievement']
    records = [dict(source_id=source, task_id=task, external_id=w['id'], source_url=w['id'],
                    raw_object_key=f'{uri}#L{i}', content_hash=digest, license_version='CC0-1.0',
                    rule_version=RULE, last_ingested_at=timestamp)
               for i, (w, (_, digest)) in enumerate(batch, 1)]
    add(db, raw, records)
    raw_ids = mapped(db, raw, [w['id'] for w in works], 'external_id', 'id',
                     raw.c.source_id == source, raw.c.task_id == task)
    add(db, rev, [dict(source_record_id=raw_ids[r['external_id']], task_id=task, run_id=run,
                       content_hash=r['content_hash'], raw_object_key=r['raw_object_key'],
                       license_version='CC0-1.0') for r in records])
    versions = mapped(db, rev, raw_ids.values(), 'source_record_id', 'id', rev.c.run_id == run)
    fields = field_ids(db, t['research_field'], works)
    payloads = []
    for w, fid in zip(works, fields, strict=True):
        details = dict(doi=w['doi'], source_identifiers=[w['id']], publication_date=w['publication_date'],
                       publication_type=w['type'], journal_or_conference=w['primary_location']['source']['display_name'])
        payloads.append(dict(title=w['title'], year=w['publication_year'], achievement_type='paper',
                             type_details=details, canonical_key=w['doi'], primary_field_id=fid,
                             abstract_text=open_abstract(w),
                             publication_status='PUBLISHED', published_at=timestamp, synthetic=False,
                             source_author_names=[a['author']['display_name'] for a in w['authorships']],
                             open_access_status={True: 'OPEN', False: 'CLOSED'}.get(w['open_access']['is_oa'], 'UNKNOWN')))
    add(db, papers, payloads)
    paper_ids = mapped(db, papers, [w['doi'] for w in works], 'canonical_key', 'id',
                       papers.c.achievement_type == 'paper')
    contributions(db, t, source, works, paper_ids)
    links, results, snapshots, events, audit = [], [], [], [], []
    for w, p in zip(works, payloads, strict=True):
        pid, rid = paper_ids[w['doi']], raw_ids[w['id']]
        links.append(dict(achievement_id=pid, source_record_id=rid, match_method='OPENALEX_ID',
                          source_values=dict(title=w['title'], source_url=w['id'])))
        results.append(dict(source_revision_id=versions[rid], rule_version=RULE, status='PASSED',
                            normalized_payload=dict(title=w['title'], year=p['year']), issues=[], achievement_id=pid))
        snapshot = dict(title=w['title'], type_details=p['type_details'], source_record_id=str(rid),
                        source_revision_id=str(versions[rid]), authorships=w['authorships'],
                        primary_field_id=str(p['primary_field_id']))
        snapshots.append(dict(achievement_id=pid, aggregate_version=1, snapshot=snapshot,
                              reason='OpenAlex initial metadata import', rule_version=RULE))
        events.append(dict(achievement_id=pid, aggregate_version=1, event_type='UPSERT'))
        audit.append(dict(actor_id=actor, entity_type='achievement', entity_id=pid, action='IMPORT',
                          trace_id=run, details=dict(source_record_id=str(rid))))
    for name, rows in [('achievement_source', links), ('etl_record_result', results),
                       ('achievement_revision', snapshots), ('outbox_event', events), ('audit_log', audit)]:
        add(db, t[name], rows)
    # 来源和署名均已写入，投影与批次检查点共享同一事务。
    index_new_records(db, t, paper_ids.values())
