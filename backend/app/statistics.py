"""公开成果概览，调用方提供统一的公开条件并管理事务。"""
from collections import Counter
from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from .contracts import Statistics

METRIC = 'public.achievements'
VERSION = 'primary-field-v2'
# 批量入库后估算行数可能滞后，优先从成果按主键关联来源，避免每项重新遍历来源库。
PUBLIC_ORDER = '/*+ JOIN_PREFIX(achievement, achievement_source, source_record) */'
REQUIRED_TRIGGERS = {
    'rev_achievement_source_insert', 'rev_achievement_source_update', 'rev_achievement_source_delete',
    'rev_achievement_update', 'rev_source_record_update', 'rev_data_source_update', 'rev_research_field_update',
}


def _guarded_revision(db):
    # 受限账号只读版本视图，无需授予 TRIGGER 权限。
    try:
        row = db.execute(text('SELECT epoch, changes FROM discovery_revision')).first()
    except DBAPIError as exc:
        if exc.orig.args[0] not in (1142, 1146, 1356, 1370, 1449):
            raise
        return None
    return [int(row.epoch), int(row.changes)] if row and row.epoch is not None else None


def discovery_current(db, tables):
    required = {'discovery_state', 'discovery_rank', 'discovery_scholar', 'public_revision'}
    if not required.issubset(tables) or db.get_isolation_level() != 'REPEATABLE READ':
        return False
    revision = _guarded_revision(db)
    if revision is None:
        return False
    state = tables['discovery_state']
    row = db.execute(select(state).where(state.c.id == 1)).first()
    return row is not None and revision == [row.epoch, row.changes]


def _public_revision(db, tables):
    if 'public_revision' not in tables or db.get_isolation_level() != 'REPEATABLE READ':
        return None
    if 'discovery_state' in tables:
        return _guarded_revision(db)
    # 同一可重复读事务内，版本和公开数据来自同一个快照。
    slots = tables['public_revision'].c
    epoch, changes = db.execute(select(
        func.max(func.if_(slots.slot == 1024, slots.revision, None)),
        func.sum(slots.revision),
    )).one()
    if epoch is None:
        return None
    # 仅恢复了表、未恢复触发器或读账号无法验证完整性时，退回精确核验。
    installed = db.scalars(text(
        "SELECT trigger_name FROM information_schema.triggers WHERE trigger_schema = DATABASE()"
    ))
    if not REQUIRED_TRIGGERS.issubset(installed):
        return None
    return [epoch, int(changes) - epoch]


def _usable_snapshot(row, revision):
    if not isinstance(row.basis_revisions, dict) or row.basis_revisions.get('public') != revision:
        return False
    if isinstance(revision, dict):
        if revision.get("size") != row.sample_size:
            return False
    try:
        data = Statistics.model_validate(row.result_payload, strict=True)
    except ValidationError:
        return False
    fields = {item.key: item.count for item in data.by_field}
    years = {item.year: item.count for item in data.by_year}
    # 未知年份不进入年度分布，类型与主领域必须各自覆盖全部样本。
    return (len(fields) == len(data.by_field) and len(years) == len(data.by_year)
            and all(n > 0 for n in (*fields.values(), *years.values(), *data.by_type.values()))
            and sum(years.values()) <= data.total == row.sample_size
            == sum(fields.values()) == sum(data.by_type.values()))


def dimension_counts(a, condition):
    dimensions = (a.c.achievement_type, a.c.year, a.c.primary_field_id)
    return (select(*dimensions, func.count().label('n')).prefix_with(PUBLIC_ORDER, dialect='mysql')
            .where(condition).group_by(*dimensions))


def overview(db, tables, condition):
    a, field = tables['achievement'], tables['research_field']
    dimensions = (a.c.achievement_type, a.c.year, a.c.primary_field_id)
    now = datetime.now(timezone.utc)
    timestamp = now.replace(tzinfo=None)
    snapshots = tables['statistics_snapshot']
    revision = _public_revision(db, tables)
    version_key = VERSION if revision is None else 'primary-field-v3'
    previous = db.execute(
        select(snapshots.c.result_payload, snapshots.c.basis_revisions, snapshots.c.sample_size)
        .where(snapshots.c.metric_key == METRIC, snapshots.c.definition_version == version_key,
               snapshots.c.period_start == now.date(), snapshots.c.period_end == now.date(),
               func.json_type(snapshots.c.filters) == 'OBJECT', func.json_length(snapshots.c.filters) == 0,
               snapshots.c.created_at.between(timestamp.replace(hour=0, minute=0, second=0, microsecond=0), timestamp))
        .order_by(snapshots.c.created_at.desc(), snapshots.c.id.desc()).limit(1)
    ).first()

    if revision is None:
        # 没有创建触发器的权限时沿用全量校验，不能用时间或记录数猜测许可状态。
        row_hash = func.unhex(func.sha2(func.json_array(
            a.c.id, *dimensions, field.c.name, field.c.taxonomy_version), 256))
        size, fingerprint = db.execute(
            select(func.count(), func.hex(func.bit_xor(row_hash)))
            .prefix_with(PUBLIC_ORDER, dialect='mysql')
            .select_from(a.join(field, a.c.primary_field_id == field.c.id)).where(condition)
        ).one()
        revision = {'size': size, 'fingerprint': fingerprint}
    if previous and _usable_snapshot(previous, revision):
        return dict(previous.result_payload, generated_at=now.isoformat())

    # 跨日仍生成当天快照，但未变化的数据无需重复扫描全部公开成果。
    if 'discovery_dimension' in tables and discovery_current(db, tables):
        groups = tables['discovery_dimension']
    else:
        groups = dimension_counts(a, condition).subquery()
    query = select(groups.c.achievement_type, groups.c.year, field.c.id, field.c.name,
                   field.c.taxonomy_version, groups.c.n).join(field, groups.c.primary_field_id == field.c.id)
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
        metric_key=METRIC, definition_version=version_key,
        taxonomy_version=next(iter(versions)) if len(versions) == 1 else ('mixed' if versions else 'none'),
        filters={}, period_start=now.date(), period_end=now.date(),
        sample_size=result['total'], data_cutoff_at=timestamp, created_at=timestamp,
        result_payload=result, basis_revisions=basis,
    ))
    return result
