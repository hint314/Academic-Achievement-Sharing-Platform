"""公开成果概览，调用方提供统一的公开条件并管理事务。"""
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import func, select

METRIC = 'public.achievements'
VERSION = 'primary-field-v2'


def overview(db, tables, condition):
    a, field = tables['achievement'], tables['research_field']
    dimensions = (a.c.achievement_type, a.c.year, field.c.id, field.c.name, field.c.taxonomy_version)
    source = a.join(field, a.c.primary_field_id == field.c.id)
    now = datetime.now(timezone.utc)
    timestamp = now.replace(tzinfo=None)
    snapshots = tables['statistics_snapshot']
    previous = db.execute(
        select(snapshots.c.result_payload, snapshots.c.basis_revisions)
        .where(snapshots.c.metric_key == METRIC, snapshots.c.definition_version == VERSION,
               snapshots.c.created_at >= timestamp.replace(hour=0, minute=0, second=0, microsecond=0))
        .order_by(snapshots.c.created_at.desc(), snapshots.c.id.desc()).limit(1)
    ).first()

    # 每次重新检查公开条件。按成果 ID 和所有分布字段计算无序指纹，
    # 避免同量替换、领域改名和来源撤权时复用旧分布。与聚合共用 MySQL 一致性读。
    row_hash = func.unhex(func.sha2(func.json_array(a.c.id, *dimensions), 256))
    size, fingerprint = db.execute(
        select(func.count(), func.hex(func.bit_xor(row_hash))).select_from(source).where(condition)
    ).one()
    revision = {'size': size, 'fingerprint': fingerprint}
    if previous and previous.basis_revisions.get('public') == revision:
        return dict(previous.result_payload, generated_at=now.isoformat())

    query = select(*dimensions, func.count()).select_from(source).where(condition).group_by(*dimensions)
    types, years, fields = Counter(), Counter(), Counter()
    versions = set()
    for kind, year, key, label, version, count in db.execute(query):
        types[kind] += count
        if year is not None:
            years[year] += count
        fields[key, label] += count
        versions.add(version)

    result = {
        'total': sum(types.values()),
        'by_type': dict(sorted(types.items())),
        'by_year': [{'year': y, 'count': years[y]} for y in sorted(years)],
        'by_field': [{'key': str(key), 'label': label, 'count': count}
                     for (key, label), count in sorted(fields.items(), key=lambda item: (-item[1], item[0]))],
        'definition': '已发布、未合并且至少有一个获许可来源的成果，每项按主领域计一次，年度分布略去未知年份。',
        'generated_at': now.isoformat(),
    }
    basis = {'taxonomy_versions': sorted(versions), 'public': revision}
    db.execute(snapshots.insert().values(
        metric_key=METRIC, definition_version=VERSION,
        taxonomy_version=next(iter(versions)) if len(versions) == 1 else ('mixed' if versions else 'none'),
        filters={}, period_start=now.date(), period_end=now.date(),
        sample_size=result['total'], data_cutoff_at=timestamp, created_at=timestamp,
        result_payload=result, basis_revisions=basis,
    ))
    return result
