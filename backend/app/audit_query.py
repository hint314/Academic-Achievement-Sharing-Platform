"""管理员只读审计查询。"""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BeforeValidator
from sqlalchemy import func, select

from . import contracts as c
from .auth import require_admin
from .db import connection, tables

router = APIRouter()


def parse_time(value: str) -> datetime:
    # 禁止将纯数字自动解释为 Unix 时间戳，统一按 UTC 查询 MySQL DATETIME。
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            utc = parsed.astimezone(timezone.utc)
            if utc.year >= 1000:
                return utc
    except (ValueError, OverflowError):
        pass
    raise ValueError('请使用带时区的 ISO 8601 时间')


AuditTime = Annotated[AwareDatetime, BeforeValidator(parse_time)]


def window_conditions(log, start_at, end_at):
    # 明细与汇总共用 UTC 左闭右开区间。
    conditions = []
    if start_at:
        conditions.append(log.created_at >= start_at.replace(tzinfo=None))
    if end_at:
        conditions.append(log.created_at < end_at.replace(tzinfo=None))
    return conditions


@router.get('/api/admin/audit-logs', summary='分页查询审计日志',
            **c.contract(c.Page[c.AuditEntry], 403, 422, access='管理员'))
def audit_logs(
    start_at: AuditTime | None = Query(None, description='起始时间（含，带时区）'),
    end_at: AuditTime | None = Query(None, description='结束时间（不含，带时区）'),
    actor_id: int | None = Query(None, ge=1, le=2**64 - 1),
    result: c.AuditResult | None = None,
    page: int = Query(1, ge=1, le=2**31 - 1),
    page_size: int = Query(20, ge=1, le=100),
    admin=Depends(require_admin), db=Depends(connection),
) -> c.Page[c.AuditEntry]:
    if start_at and end_at and start_at >= end_at:
        raise HTTPException(422, '起始时间必须早于结束时间')

    log = tables()['audit_log'].c
    conditions = window_conditions(log, start_at, end_at)
    if actor_id is not None:
        conditions.append(log.actor_id == actor_id)
    if result:
        conditions.append(log.result == result)

    # 仅投影公开给管理员的摘要字段，不读取 details 和 trace_id。
    query = select(log.id, log.actor_id, log.entity_type, log.entity_id, log.action,
                   log.result, log.created_at).where(*conditions)
    total = db.scalar(select(func.count(log.id)).where(*conditions))
    rows = db.execute(query.order_by(log.created_at.desc(), log.id.desc())
                      .offset((page - 1) * page_size).limit(page_size))
    items = [c.AuditEntry(
        id=str(row.id), actor_id=str(row.actor_id) if row.actor_id is not None else None,
        entity_type=row.entity_type, entity_id=str(row.entity_id) if row.entity_id is not None else None,
        action=row.action, result=row.result, created_at=row.created_at.replace(tzinfo=timezone.utc),
    ) for row in rows]
    return c.Page[c.AuditEntry](items=items, total=total, page=page, page_size=page_size)
