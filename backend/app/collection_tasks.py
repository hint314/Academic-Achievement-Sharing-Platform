"""供 create_app(router) 挂载的管理员采集任务接口。"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import auth, contracts, collection_service as service
from .claims import Command, Identifier, Input, RequestKey, mutation
from .db import connection, tables

router = APIRouter(prefix='/api/admin', dependencies=[
    Depends(auth.browser_write_protection), Depends(auth.require_admin)])
TaskId = Annotated[int, Path(ge=1, le=2**64 - 1)]


class Parameters(Input):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(strict=True, ge=1, le=25)


class CreateTask(Input):
    source_id: Identifier
    request_key: RequestKey
    parameters: Parameters


class Progress(BaseModel):
    published: int = Field(ge=0)
    unchanged: int = Field(ge=0)
    review_required: int = Field(ge=0)
    failed: int = Field(ge=0)


class CollectionTask(BaseModel):
    task_id: Identifier
    source_id: Identifier
    run_id: str
    version: Identifier
    status: Literal['PENDING', 'RUNNING', 'PAUSED', 'RETRYING', 'FAILED', 'SUCCEEDED', 'STOPPED']
    progress: Progress
    processed: int = Field(ge=0)
    total: int | None = Field(ge=0)
    error_code: str | None


class TaskList(BaseModel):
    items: list[CollectionTask]


class CollectionSource(BaseModel):
    source_id: Identifier
    name: str


class SourceList(BaseModel):
    items: list[CollectionSource]


def contract(model, *errors, write=False, status=200):
    options = contracts.contract(model, 403, *errors, access='管理员', write=write)
    if status != 200:
        options['responses'][status] = options['responses'].pop(200)
    return dict(response_model=model, status_code=status, **options)


@router.get('/collection-sources', summary='可用采集来源', **contract(SourceList))
def sources(db=Depends(connection)):
    source = tables()['data_source']
    rows = db.execute(select(source).order_by(source.c.id))
    return {'items': [{'source_id': str(row.id), 'name': row.name}
                      for row in rows if service.source_key(row)]}


@router.get('/collection-tasks', summary='后台采集任务列表', **contract(TaskList))
def list_tasks(db=Depends(connection)):
    rows = db.execute(service.jobs().order_by(tables()['ingestion_task'].c.id.desc()))
    return {'items': [service.view(row) for row in rows]}


@router.get('/collection-tasks/{task_id}', summary='查询采集进度', **contract(CollectionTask, 404, 422))
def detail(task_id: TaskId, db=Depends(connection)):
    return service.view(service.find(db, task_id))


@router.post('/collection-tasks', summary='创建采集任务',
             **contract(CollectionTask, 409, 422, write=True, status=202))
def create_task(payload: CreateTask, actor=Depends(auth.require_csrf)):
    with mutation() as db:
        return service.create(db, actor.id, payload)


def register_action(action, summary):
    @router.post('/collection-tasks/{task_id}/' + action, summary=summary, name='collection_' + action,
                 **contract(CollectionTask, 404, 409, 422, write=True))
    def apply(task_id: TaskId, payload: Command, actor=Depends(auth.require_csrf)):
        with mutation() as db:
            return service.command(db, task_id, actor.id, action, payload)


register_action('pauses', '暂停采集')
register_action('resumptions', '恢复采集')
register_action('stops', '停止采集')
register_action('retries', '重试失败任务')
