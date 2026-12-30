"""现行 HTTP 响应、权限与错误契约。仅提供文档元数据，兼容历史数据的返回格式。"""
from typing import Generic, Literal, TypeVar

from pydantic import AwareDatetime, BaseModel

Item = TypeVar('Item')
ClaimStatus = Literal['PENDING_VERIFICATION', 'PENDING_REVIEW', 'APPROVED', 'REJECTED', 'WITHDRAWN']
AchievementType = Literal['paper', 'patent', 'project', 'award']
AccessStatus = Literal['OPEN', 'CLOSED', 'UNKNOWN']
AuditResult = Literal['SUCCESS', 'REJECTED', 'FAILED']


class AuditEntry(BaseModel):
    id: str
    actor_id: str | None
    entity_type: str
    entity_id: str | None
    action: str
    result: AuditResult
    created_at: AwareDatetime


class Page(BaseModel, Generic[Item]):
    items: list[Item]
    total: int
    page: int
    page_size: int


class WorkLinks(BaseModel):
    title: str
    primary: str
    version: str
    field_ids: list[str]
    latest_review_id: str | None


class Health(BaseModel):
    status: str
    service: str
    database: str
    version: str


class Achievement(BaseModel):
    excerpt: str | None = None
    id: str
    title: str
    achievement_type: AchievementType
    year: int | None
    open_access_status: AccessStatus
    synthetic: bool
    version: str
    updated_at: str


class Author(BaseModel):
    id: str
    name: str
    order: int | None
    role: Literal['AUTHOR', 'INVENTOR', 'PROJECT_MEMBER', 'AWARD_RECIPIENT']


class Source(BaseModel):
    name: str
    url: str | None
    ingested_at: str


class AchievementDetail(Achievement):
    fields: list[str] = []
    abstract: str | None
    type_details: dict[str, object]
    authors: list[Author]
    sources: list[Source]


class PublicScholar(BaseModel):
    id: str
    name: str
    interests: list[str]
    portal_id: str
    claimed: bool
    public_bio: str | None
    homepage_url: str | None
    items: list[Achievement]


class YearCount(BaseModel):
    year: int
    count: int


class FieldCount(BaseModel):
    key: str
    label: str
    count: int


class Statistics(BaseModel):
    by_field: list[FieldCount]
    total: int
    by_type: dict[str, int]
    by_year: list[YearCount]
    definition: str
    generated_at: str


class Account(BaseModel):
    id: str
    login_name: str
    role: Literal['USER', 'SCHOLAR', 'ADMIN']
    active: bool
    created_at: str


class Session(BaseModel):
    account: Account
    csrf_token: str
    expires_at: str


class Message(BaseModel):
    message: str


class PortalGrant(BaseModel):
    id: str
    scholar_id: str
    name: str
    public: bool


class PortalList(BaseModel):
    items: list[PortalGrant]


class EditablePortal(PortalGrant):
    public_bio: str | None
    can_manage: bool
    version: str
    research_interests: list[str]
    homepage_url: str | None


class ClaimReceipt(BaseModel):
    id: str
    status: ClaimStatus
    version: str


class ClaimSummary(ClaimReceipt):
    portal_id: str
    scholar_id: str
    scholar_name: str
    supplement_requested: bool
    created_at: str


class AdminClaimSummary(ClaimSummary):
    applicant_login: str
    claimed_institution: str | None


class Link(BaseModel):
    label: str
    url: str


class MaterialView(BaseModel):
    version: int
    created_at: str
    note: str
    links: list[Link]


class ClaimDetail(ClaimSummary):
    claimed_name: str
    claimed_institution: str
    contact: str | None
    decision_reason: str | None
    supplement_reason: str | None
    reviewed_at: str | None
    materials: list[MaterialView]


class ReviewEvent(BaseModel):
    action: str
    reason: str
    internal_note: str
    actor_id: str
    created_at: str
    version: str


class AdminClaimDetail(ClaimDetail):
    applicant_login: str
    review_history: list[ReviewEvent]


class FieldError(BaseModel):
    field: str
    message: str


class ApiError(BaseModel):
    detail: str
    errors: list[FieldError] | None = None


ERRORS = {
    401: '登录失败或会话失效',
    403: '来源、CSRF、角色或资源权限校验失败',
    404: '资源不存在或不可见',
    409: '唯一性、状态、幂等键或版本冲突',
    422: '参数校验失败',
    429: '请求过于频繁，按 Retry-After 重试',
    503: "外部服务暂不可用",
}


def contract(model, *errors, access='公开', write=False, created=False, replay=False):
    # 在 OpenAPI 中声明中间件与依赖读取的参数，避免改变原有的错误码和校验顺序。
    responses = {201 if created else 200: {'model': model}}
    if replay:
        responses[200] = {'model': model, 'description': '相同申请重放'}
    codes = set(errors)
    parameters = []
    private = access != '公开'
    if private:
        codes.add(401)
        parameters.append({'in': 'cookie', 'name': 'aasp_session', 'required': True,
                           'schema': {'type': 'string'}})
    if write:
        codes.add(403)
        parameters.append({'in': 'header', 'name': 'X-AASP-Client', 'required': True,
                           'schema': {'type': 'string', 'const': 'web'}})
        if private:
            parameters.append({'in': 'header', 'name': 'X-CSRF-Token', 'required': True,
                               'schema': {'type': 'string'}})
    for code in sorted(codes):
        responses[code] = {'model': ApiError, 'description': ERRORS[code]}
    return {'responses': responses, 'openapi_extra': {'parameters': parameters, 'x-access': access}}
