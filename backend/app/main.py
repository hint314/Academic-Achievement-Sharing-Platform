"""Public read API and authenticated account/permission endpoints."""
import re
from uuid import uuid4
import logging
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import iter_route_contexts
from pydantic import AfterValidator, Field
from sqlalchemy import and_, exists, select

from . import contracts as c
from .ai import ai_router
from .assistant import assistant_router
from .fulltext import reader_router
from .db import connection, tables
from .search import search_achievements
from .statistics import overview
from .auth import allowed_origins, router as auth_router
from .audit_query import router as audit_router
from .claims import router as claims_router
from .collection_tasks import router as collection_router
from .reviews import router as reviews_router

from .portal_requests import request_router, visible_ids
from .discovery import discovery_router
from .catalog import router as catalog_router, public_router as field_router
from .registry import router as registry_router

public_router = APIRouter()


async def validation_error(request, error):
    # Never echo rejected passwords, tokens or request bodies in 422 responses.
    return JSONResponse(status_code=422, content={'detail': '提交内容不符合要求，请检查字段格式和长度',
        'errors': [{'field': '.'.join(str(part) for part in item['loc']), 'message': item['msg']}
                   for item in error.errors()]})


async def private_response_headers(request, call_next):
    trace = uuid4().hex
    try:
        response = await call_next(request)
    except Exception:
        request.app.state.server_errors = getattr(request.app.state, 'server_errors', 0) + 1
        logging.getLogger(__name__).error('请求异常 trace_id=%s', trace)
        raise
    if response.status_code >= 500:
        logging.getLogger(__name__).error('接口错误 status=%s trace_id=%s', response.status_code, trace)
        request.app.state.server_errors = getattr(request.app.state, 'server_errors', 0) + 1
    if request.url.path.startswith(('/api/auth/', '/api/me/', '/api/admin/')):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Pragma'] = 'no-cache'
    response.headers['X-Trace-Id'] = trace
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


def public_condition(t, *, reader=None):
    a, link, raw, source = (t[name] for name in ('achievement', 'achievement_source', 'source_record', 'data_source'))
    linked = select(link.c.achievement_id).where(link.c.achievement_id == a.c.id)
    # 仅在同一可重复读快照、所有来源均获许可时，非空外键可保证每条关联都有合法来源。
    if reader is None or reader.scalar(select(exists().where(source.c.license_status != 'APPROVED'))):
        linked = linked.select_from(link.join(raw).join(source)).where(source.c.license_status == 'APPROVED')
    permitted_source = exists(linked)
    return and_(a.c.publication_status == 'PUBLISHED', a.c.merged_into_id.is_(None), permitted_source)


def summary(row):
    return {
        'id': str(row.id), 'title': row.title, 'achievement_type': row.achievement_type,
        'year': row.year, 'open_access_status': row.open_access_status,
        'synthetic': bool(row.synthetic), 'version': str(row.version),
        'updated_at': row.updated_at.replace(tzinfo=timezone.utc).isoformat(),
    }


@public_router.get('/api/health', summary='健康检查',
         **c.contract(c.Health))
def health(db=Depends(connection)):
    db.execute(select(1))
    return {'status': 'ok', 'service': 'AASP', 'database': 'mysql', 'version': '0.1.0'}


def check_year(year: int) -> int:
    # 上限随请求年份变化，避免将启动年份固化到接口快照。
    if year > datetime.now().year + 1:
        raise ValueError('年份不能超过下一自然年')
    return year


@public_router.get('/api/achievements', summary='检索公开成果',
         **c.contract(c.Page[c.Achievement], 422))
def achievements(
    q: str = Query('', max_length=200),
    include_secondary: bool = False,
    institution: str = Query('', max_length=255),
    source: str = Query('', max_length=100),
    achievement_type: c.AchievementType | None = None,
    field_id: list[Annotated[int, Field(ge=1, le=2**64 - 1)]] | None = Query(
        None, description='主领域 ID。可重复传入，匹配任一所选主领域。',
    ),
    year: Annotated[int, Field(ge=1900), AfterValidator(check_year)] | None = Query(
        None, description='1900 年至服务端当前年份的下一年（含）',
    ),
    open_access: c.AccessStatus | None = None,
    sort: Literal['newest', 'oldest', 'relevance'] = 'newest',
    page: int = Query(1, ge=1, le=10000),
    page_size: int = Query(20, ge=1, le=100),
    db=Depends(connection),
):
    t = tables()
    db.execution_options(isolation_level="REPEATABLE READ")
    visible = public_condition(t, reader=db)
    secondary_filter = bool(include_secondary and field_id)
    if secondary_filter:
        link = t['achievement_field']
        extra = select(link.c.achievement_id).where(link.c.field_id.in_(field_id))
        a = t['achievement']
        visible &= a.c.primary_field_id.in_(field_id) | a.c.id.in_(extra)
        field_id = None
    rows, total = search_achievements(
        db, t, visible, q=q, achievement_type=achievement_type,
        field_ids=field_id, year=year, open_access=open_access, sort=sort, page=page, page_size=page_size,
        institution=institution, source=source, secondary_filter=secondary_filter,
    )
    items = []
    for row in rows:
        item = summary(row)
        if q.strip() and row.abstract_text:
            offset = row.abstract_text.lower().find(q.strip().lower())
            if offset >= 0:
                start = max(0, offset - 55)
                end = offset + len(q.strip()) + 80
                item['excerpt'] = ('…' if start else '') + row.abstract_text[start:end] + ('…' if end < len(row.abstract_text) else '')
        items.append(item)
    return {'items': items, 'total': total, 'page': page, 'page_size': page_size}


@public_router.get('/api/achievements/{achievement_id}', summary='查看成果与来源',
         **c.contract(c.AchievementDetail, 404, 422))
def achievement_detail(achievement_id: int, db=Depends(connection)):
    t = tables()
    a = t['achievement']
    row = db.execute(select(a).where(a.c.id == achievement_id, public_condition(t))).first()
    if not row:
        raise HTTPException(404, '成果不存在或当前不可公开访问')
    rel, scholar, mapping, raw, source = (t[n] for n in ('achievement_scholar', 'scholar', 'achievement_source', 'source_record', 'data_source'))
    authors = db.execute(
        select(scholar.c.id, scholar.c.name, rel.c.author_order, rel.c.relation_role)
        .select_from(rel.join(scholar)).where(rel.c.achievement_id == achievement_id)
        .order_by(rel.c.author_order.is_(None), rel.c.author_order, rel.c.id)
    ).all()
    sources = db.execute(
        select(source.c.name, raw.c.source_url, raw.c.last_ingested_at)
        .select_from(mapping.join(raw).join(source))
        .where(mapping.c.achievement_id == achievement_id, source.c.license_status == 'APPROVED')
    ).all()
    f, link = t['research_field'], t['achievement_field']
    ids = select(link.c.field_id).where(link.c.achievement_id == achievement_id)
    fields = [x.name for x in db.execute(select(f.c.name).where(
        (f.c.id == row.primary_field_id) | f.c.id.in_(ids)).order_by((f.c.id == row.primary_field_id).desc(), f.c.id))]
    return {
        **summary(row), 'fields': fields, 'abstract': row.abstract_text,
        'type_details': {k: v for k, v in row.type_details.items() if k not in ('orcids', 'institutions', 'registry_venue')},
        'authors': [{'id': str(author.id), 'name': author.name, 'order': author.author_order, 'role': author.relation_role} for author in authors],
        'sources': [{'name': s.name, 'url': s.source_url if (s.source_url or '').startswith('https://') else None,
                     'ingested_at': s.last_ingested_at.replace(tzinfo=timezone.utc).isoformat()} for s in sources],
    }


@public_router.get('/api/scholars/{scholar_id}', summary='按学者 ID 查询公开门户',
         **c.contract(c.PublicScholar, 404, 422))
def scholar_detail(scholar_id: int, db=Depends(connection)):
    t = tables()
    scholar, portal, a = (t[n] for n in ('scholar', 'scholar_portal', 'achievement'))
    person = db.execute(select(scholar.c.id, scholar.c.name, scholar.c.research_interests, scholar.c.homepage_url,
                               portal.c.id.label('portal_id'), portal.c.public_bio)
                        .select_from(scholar.join(portal)).where(scholar.c.id == scholar_id, portal.c.public.is_(True))).first()
    if not person:
        raise HTTPException(404, '学者门户不存在或当前不可公开访问')
    items = db.execute(select(a).where(a.c.id.in_(visible_ids(t, person.portal_id, scholar_id)), public_condition(t))
                       .order_by(a.c.year.desc(), a.c.id)).all()
    grant = t['portal_authorization']
    claimed = db.execute(select(grant.c.portal_id).where(grant.c.portal_id == person.portal_id)).first() is not None
    return {'id': str(person.id), 'name': person.name, 'interests': person.research_interests or [],
            'portal_id': str(person.portal_id), 'claimed': claimed, 'public_bio': person.public_bio,
            'homepage_url': person.homepage_url if (person.homepage_url or '').startswith('https://') else None,
            'items': [summary(row) for row in items]}


@public_router.get('/api/statistics', summary='全库公开成果统计',
         **c.contract(c.Statistics))
def statistics(db=Depends(connection)):
    t = tables()
    # 版本核验与聚合必须读取同一份公开数据快照。
    db.execution_options(isolation_level="REPEATABLE READ")
    with db.begin():
        return overview(db, t, public_condition(t, reader=db))


def create_app(*extra_routers: APIRouter) -> FastAPI:
    """每次创建独立应用，联调路由不会写入默认实例。"""
    application = FastAPI(title='AASP', description='学术成果分享平台 · 本地工程', version='0.1.0')
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins(),
        allow_credentials=True,
        expose_headers=['X-Trace-Id'],
        allow_methods=['GET', 'POST', 'PATCH'],
        allow_headers=['Content-Type', 'X-AASP-Client', 'X-CSRF-Token'],
    )
    application.include_router(auth_router)
    application.include_router(ai_router(public_condition))
    application.include_router(assistant_router(achievements, public_condition, statistics))
    application.include_router(reader_router(public_condition))
    application.include_router(audit_router)
    application.include_router(claims_router)
    application.include_router(collection_router)
    application.include_router(reviews_router)
    application.include_router(catalog_router)
    application.include_router(field_router)
    application.include_router(registry_router)
    application.add_exception_handler(RequestValidationError, validation_error)
    application.middleware('http')(private_response_headers)
    application.include_router(request_router(public_condition))
    application.include_router(discovery_router(public_condition))
    application.include_router(public_router)
    for router in extra_routers:
        application.include_router(router)
    # 逐层展开前缀，避免同一路径在请求分派与 OpenAPI 中指向不同处理器。
    seen = set()
    for route in iter_route_contexts(application.routes):
        for method in route.methods or ():
            key = (method, re.sub(r'\{[^}]+\}', '{}', route.path))
            if key in seen:
                raise ValueError(f'Duplicate route: {method} {route.path}')
            seen.add(key)
    return application


app = create_app()
