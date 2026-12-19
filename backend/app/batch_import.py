"""离线导入单来源论文 JSONL，按批次和原文件行号输出对账。"""
import argparse
import hashlib
import json
import re
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool, StrictInt, StringConstraints, ValidationError, field_validator
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import DataError, SQLAlchemyError

from . import collect
from .db import engine, tables
from .quality import decode_record, valid_id

OUTCOMES = ('published', 'unchanged', 'review_required', 'failed')
NonemptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Manifest(BaseModel):
    batch_id: NonemptyText
    source: NonemptyText
    achievement_type: Literal['paper']
    acquired_at: str
    count: Annotated[StrictInt, Field(ge=0)]
    license_basis: NonemptyText
    synthetic: StrictBool
    file: str
    sha256: str | None = None

    @field_validator('source')
    @classmethod
    def supported_source(cls, value):
        if value not in collect.SOURCES:
            raise ValueError('不支持的来源')
        return value

    @field_validator('acquired_at')
    @classmethod
    def aware_timestamp(cls, value):
        if datetime.fromisoformat(value).utcoffset() is None:
            raise ValueError('获取时间需包含时区')
        return value

    @field_validator('file')
    @classmethod
    def jsonl_filename(cls, value):
        if re.search(r'[/\\:\x00]', value) or Path(value).suffix.lower() != '.jsonl':
            raise ValueError('填写清单同目录下的 JSONL 文件名')
        return value


class BatchInputError(ValueError):
    """批次约定未通过校验，未开始入库。"""


def parse_line(line, number, manifest):
    try:
        work = decode_record(line)
    except (ValueError, RecursionError):
        return 'INVALID_JSON'
    if not isinstance(work, dict):
        return 'RECORD_NOT_OBJECT'
    if work.get('synthetic', False) is not manifest.synthetic:
        raise BatchInputError(f'第 {number} 行的模拟标记与清单不一致')
    if work.get('source', manifest.source) != manifest.source:
        raise BatchInputError(f'第 {number} 行的来源与清单不一致')
    identity = work.get('id')
    if isinstance(identity, str) and any(
        identity.startswith(spec['prefix']) for source, spec in collect.SOURCES.items() if source != manifest.source
    ):
        raise BatchInputError(f'第 {number} 行的来源与清单不一致')
    return work if valid_id(identity, manifest.source) else 'INVALID_SOURCE_ID'


def read_batch(path):
    try:
        manifest = Manifest.model_validate_json(path.read_bytes())
    except ValidationError as exc:
        fields = ', '.join('.'.join(map(str, error['loc'])) or 'JSON' for error in exc.errors())
        raise BatchInputError(f'清单字段无效：{fields}') from exc
    digest = hashlib.sha256()
    rows = []
    with path.with_name(manifest.file).open('rb') as records:
        for number, line in enumerate(records, 1):
            if number == 1 and line.startswith(b'\xef\xbb\xbf'):
                raise BatchInputError('请使用无 BOM 的 UTF-8 文件')
            digest.update(line)
            rows.append(parse_line(line, number, manifest))
    if len(rows) != manifest.count:
        raise BatchInputError(f'清单声明 {manifest.count} 行，JSONL 实际有 {len(rows)} 行')
    checksum = digest.hexdigest()
    if 'sha256' in manifest.model_fields_set and manifest.sha256 != checksum:
        raise BatchInputError('文件 SHA-256 与清单不一致')
    return manifest, checksum, rows


def previous_rows(db, task, source_id, manifest, digest):
    checkpoint = db.scalar(select(task.c.checkpoint).where(
        task.c.source_id == source_id, task.c.status == 'SUCCEEDED',
        task.c.parameters['kind'].as_string() == 'offline_batch',
        task.c.parameters['batch_id'].as_string() == manifest.batch_id,
        task.c.parameters['file_sha256'].as_string() == digest,
        task.c.parameters['synthetic'].as_boolean() == manifest.synthetic,
    ).order_by(task.c.id.desc()).limit(1))
    return {row['line']: row for row in (checkpoint or {}).get('rows', []) if row['status'] != 'failed'}


def evidence_reference(db, t, source_id, identity, digest):
    raw, revision, result = (t[name] for name in ('source_record', 'source_record_revision', 'etl_record_result'))
    row = db.execute(select(raw.c.id.label('source_record_id'), revision.c.id.label('source_revision_id'),
                            raw.c.raw_object_key, result.c.id.label('etl_result_id'), result.c.issues)
                     .outerjoin_from(raw, revision, (revision.c.source_record_id == raw.c.id)
                                     & (revision.c.content_hash == digest))
                     .outerjoin_from(revision, result).where(
                         raw.c.source_id == source_id, raw.c.external_id == identity, raw.c.content_hash == digest,
                     ).order_by(revision.c.id.desc(), result.c.id.desc()).limit(1)).one()
    return {'source_record_id': str(row.source_record_id), 'raw_object_key': row.raw_object_key,
            'source_revision_id': str(row.source_revision_id) if row.source_revision_id is not None else None,
            'etl_result_id': str(row.etl_result_id) if row.etl_result_id is not None else None,
            'issues': row.issues or []}


def import_line(db, t, work, task_id, run_id, actor_id, source_id, manifest, seen):
    if isinstance(work, str):
        return {'status': 'failed', 'issues': [work]}
    identity = work['id']
    try:
        _, digest = collect.raw_evidence(work)
        key = (identity, digest)
        if key in seen:
            return {**seen[key], 'status': 'unchanged'}
        with db.begin_nested():
            status = collect.import_record(db, t, work, task_id, run_id, source_id, actor_id,
                                           manifest.source, synthetic=manifest.synthetic)
            evidence = evidence_reference(db, t, source_id, identity, digest)
    except (AttributeError, KeyError, TypeError, ValueError, DataError, RecursionError):
        # 导入器拒绝坏字段时，只撤销这一行的数据库写入。
        return {'external_id': identity, 'status': 'failed', 'issues': ['RECORD_INVALID']}
    result = {'external_id': identity, 'status': status, **evidence}
    seen[key] = result
    return result


def import_batch(path):
    manifest, digest, rows = read_batch(Path(path))
    database = engine()
    schema = database.url.database or ''
    if manifest.synthetic and not re.fullmatch(r'aasp_test_[A-Za-z0-9_]+', schema):
        raise BatchInputError('模拟批次只能导入 aasp_test_ 开头的隔离测试库')

    t = tables()
    # 同一数据库只执行一个离线批次，使并发提交的同一文件也能安全重放。
    lock_name = 'aasp:offline:' + hashlib.sha256(schema.encode()).hexdigest()[:32]
    with database.connect() as db:
        if db.scalar(select(func.get_lock(lock_name, 10))) != 1:
            raise BatchInputError('已有离线批次正在导入，请稍后重试')
        try:
            db.commit()
            with db.begin():
                return store_batch(db, t, manifest, digest, rows)
        finally:
            db.execute(select(func.release_lock(lock_name)))


def store_batch(db, t, manifest, digest, rows):
    actor_id, source_id = collect.ensure_context(db, t, manifest.source)
    source = t['data_source']
    policy = db.execute(select(source.c.enabled, source.c.license_status)
                        .where(source.c.id == source_id).with_for_update()).one()
    if not policy.enabled or policy.license_status != 'APPROVED':
        raise BatchInputError('来源已停用或许可未批准')

    task = t['ingestion_task']
    parameters = {**manifest.model_dump(exclude_none=True), 'kind': 'offline_batch', 'file_sha256': digest}
    previous = previous_rows(db, task, source_id, manifest, digest)
    run_id = str(uuid.uuid4())
    started_at = collect.now()
    task_id = db.execute(insert(task).values(
        source_id=source_id, requested_by=actor_id, run_id=run_id, status='RUNNING',
        parameters=parameters, started_at=started_at, heartbeat_at=started_at,
    )).inserted_primary_key[0]

    progress = dict.fromkeys(OUTCOMES, 0)
    reconciliation = []
    seen = {}
    for number, work in enumerate(rows, 1):
        if number in previous:
            result = {**previous[number], 'status': 'unchanged'}
        else:
            result = import_line(db, t, work, task_id, run_id, actor_id, source_id, manifest, seen)
        progress[result['status']] += 1
        reconciliation.append({**result, 'line': number})

    finished_at = collect.now()
    db.execute(update(task).where(task.c.id == task_id).values(
        status='SUCCEEDED', progress=progress, checkpoint={'rows': reconciliation},
        error_code='RECORD_INVALID' if progress['failed'] else None,
        finished_at=finished_at, heartbeat_at=finished_at,
    ))
    return {'batch_id': manifest.batch_id, 'source': manifest.source, 'file': manifest.file,
            'file_sha256': digest, 'task_id': str(task_id), 'run_id': run_id, 'synthetic': manifest.synthetic,
            'total': manifest.count, 'progress': progress, 'rows': reconciliation}


def main():
    parser = argparse.ArgumentParser(description='离线导入单来源论文批次并输出 JSON 对账')
    parser.add_argument('manifest', type=Path, help='批次清单 JSON 路径')
    args = parser.parse_args()
    try:
        report = import_batch(args.manifest)
    except (BatchInputError, OSError, RuntimeError) as exc:
        parser.exit(2, f'{exc}\n')
    except SQLAlchemyError:
        parser.exit(2, '数据库写入失败，本批次未提交。\n')
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 1 if report['progress']['failed'] else 0


if __name__ == '__main__':
    sys.exit(main())
