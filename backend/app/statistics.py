"""公开成果概览，调用方提供统一的公开条件并管理事务。"""
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import func, select

METRIC = 'public.achievements'
VERSION = 'primary-field-v1'


def overview(db, tables, condition):
    a, field = tables['achievement'], tables['research_field']
    dimensions = (a.c.achievement_type, a.c.year, field.c.id, field.c.name, field.c.taxonomy_version)
    # 一条查询保证三种分布使用同一批成果。来源许可由 EXISTS 判断，避免多来源重复计数。
    query = (select(*dimensions, func.count())
             .select_from(a.join(field, a.c.primary_field_id == field.c.id))
             .where(condition).group_by(*dimensions))
    now = datetime.now(timezone.utc)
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
    snapshots = tables['statistics_snapshot']
    # 每次都重新核算权限。同一天相同分布只保存一次，避免页面刷新不断写入。
    basis = {'taxonomy_versions': sorted(versions)}
    previous = db.execute(
        select(snapshots.c.result_payload, snapshots.c.created_at, snapshots.c.basis_revisions)
        .where(snapshots.c.metric_key == METRIC, snapshots.c.definition_version == VERSION)
        .order_by(snapshots.c.created_at.desc(), snapshots.c.id.desc()).limit(1)
    ).first()
    if previous and previous.created_at.date() == now.date() and previous.basis_revisions == basis:
        comparable = dict(previous.result_payload, generated_at=result['generated_at'])
        if comparable == result:
            return result

    timestamp = now.replace(tzinfo=None)
    db.execute(snapshots.insert().values(
        metric_key=METRIC, definition_version=VERSION,
        taxonomy_version=next(iter(versions)) if len(versions) == 1 else ('mixed' if versions else 'none'),
        filters={}, period_start=now.date(), period_end=now.date(),
        sample_size=result['total'], data_cutoff_at=timestamp, created_at=timestamp,
        result_payload=result, basis_revisions=basis,
    ))
    return result
