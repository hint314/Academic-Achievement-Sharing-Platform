"""Database-backed local accounts, revocable cookie sessions and permission guards."""
import hashlib
import hmac
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.exc import IntegrityError

from . import contracts
from .db import connection, database_url, engine, load_environment, tables

COOKIE = 'aasp_session'
SESSION_SECONDS = 8 * 60 * 60
LOGIN_WINDOW = timedelta(minutes=15)
SCRYPT_N, SCRYPT_R, SCRYPT_P = 32768, 8, 3


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def allowed_origins():
    load_environment()
    return [value.strip() for value in os.getenv(
        'AASP_ALLOWED_ORIGINS',
        'http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:8000,http://localhost:8000',
    ).split(',') if value.strip()]


def secure_cookie():
    load_environment()
    return os.getenv('AASP_COOKIE_SECURE', 'false').lower() == 'true'


def password_hash(password: str, salt: bytes | None = None):
    salt = salt if salt is not None else secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode('utf-8'), salt=salt, n=SCRYPT_N, r=SCRYPT_R,
                             p=SCRYPT_P, maxmem=64 * 1024 * 1024, dklen=64)
    return f'scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${derived.hex()}'


_DUMMY_HASH = password_hash('dummy-password-for-timing-only', b'AASP-dummy-salt!!')


def verify_password(password: str, encoded: str):
    try:
        algorithm, n, r, p, salt, digest = encoded.split('$')
        if (algorithm, n, r, p) != ('scrypt', str(SCRYPT_N), str(SCRYPT_R), str(SCRYPT_P)):
            return False
        if len(salt) != 32 or len(digest) != 128:
            return False
        return hmac.compare_digest(password_hash(password, bytes.fromhex(salt)), encoded)
    except (ValueError, TypeError):
        return False


class Credentials(BaseModel):
    model_config = ConfigDict(extra='forbid')
    login_name: str = Field(min_length=3, max_length=40, pattern=r'^[a-z][a-z0-9_.-]*$')
    password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator('login_name', mode='before')
    @classmethod
    def normalize_login(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class Registration(Credentials):
    password: SecretStr = Field(min_length=12, max_length=128)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    current_password: SecretStr = Field(min_length=1, max_length=128)
    new_password: SecretStr = Field(min_length=12, max_length=128)


class AccountStatus(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    active: bool
    reason: str = Field(min_length=2, max_length=500)

    @field_validator('reason')
    @classmethod
    def clean_reason(cls, value):
        value = value.strip()
        if len(value) < 2:
            raise ValueError('请填写至少两个字的操作原因')
        return value


def account_view(row):
    return {'id': str(row.id), 'login_name': row.login_name, 'role': row.role,
            'active': bool(row.active), 'created_at': row.created_at.replace(tzinfo=timezone.utc).isoformat()}


def audit(db, action, actor_id=None, target_id=None, result='SUCCESS', **details):
    db.execute(insert(tables()['audit_log']).values(
        actor_id=actor_id, entity_type='account', entity_id=target_id,
        action=action, trace_id=uuid.uuid4().hex, result=result, details=details,
    ))


def browser_write_protection(request: Request):
    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        return
    if (request.headers.get('X-AASP-Client') != 'web'
            or request.headers.get('Sec-Fetch-Site') == 'cross-site'
            or (request.headers.get('Origin') is not None
                and request.headers['Origin'] not in allowed_origins())):
        raise HTTPException(403, '请求来源校验失败，请从本站页面重试')


router = APIRouter(prefix='/api', dependencies=[Depends(browser_write_protection)])


def token_digest(value):
    return hashlib.sha256(value.encode('ascii')).hexdigest()


def request_token(request):
    value = request.cookies.get(COOKIE, '')
    return value if re.fullmatch(r'[A-Za-z0-9_-]{43}', value) else None


def current_identity(request: Request, db=Depends(connection)):
    token = request_token(request)
    if not token:
        raise HTTPException(401, '请先登录')
    t = tables()
    a, s, c = (t[name] for name in ('account', 'auth_session', 'account_credential'))
    row = db.execute(select(a, s.c.token_hash, s.c.csrf_token, s.c.expires_at)
                     .select_from(a.join(s).join(c))
                     .where(s.c.token_hash == token_digest(token), s.c.expires_at > now(),
                            a.c.active.is_(True))).first()
    if not row:
        raise HTTPException(401, '登录已失效，请重新登录')
    return row


def require_csrf(request: Request, identity=Depends(current_identity)):
    supplied = request.headers.get('X-CSRF-Token', '')
    if not hmac.compare_digest(supplied.encode(), identity.csrf_token.encode()):
        raise HTTPException(403, '安全校验失败，请刷新页面后重试')
    return identity


def require_admin(identity=Depends(current_identity)):
    if identity.role != 'ADMIN':
        raise HTTPException(403, '此操作需要管理员权限')
    return identity


def require_portal_access(portal_id: int, identity, db, lock=False):
    """Used by this milestone's private preview and later portal write commands."""
    t = tables()
    portal = t['scholar_portal']
    statement = select(portal).where(portal.c.id == portal_id)
    value = db.execute(statement.with_for_update() if lock else statement).first()
    if identity.role != 'ADMIN':
        auth = t['portal_authorization']
        statement = select(auth.c.portal_id).where(auth.c.portal_id == portal_id, auth.c.account_id == identity.id)
        granted = identity.role == 'SCHOLAR' and db.execute(statement.with_for_update() if lock else statement).first()
        if not granted:
            raise HTTPException(403, '你没有此门户的维护授权')
    if not value:
        raise HTTPException(404, '门户不存在')
    return value


def consume_attempt(purpose, key, limit, window):
    """Persist and lock each counter, including across API process restarts."""
    t = tables()['auth_rate_limit']
    bucket = hashlib.sha256((purpose + ':' + key).encode()).hexdigest()
    instant = now()
    with engine().begin() as db:
        statement = mysql_insert(t).values(bucket_key=bucket, window_start=instant, attempts=0)
        db.execute(statement.on_duplicate_key_update(bucket_key=statement.inserted.bucket_key))
        row = db.execute(select(t).where(t.c.bucket_key == bucket).with_for_update()).one()
        expired = row.window_start + window <= instant
        allowed = expired or row.attempts < limit
        if allowed:
            db.execute(update(t).where(t.c.bucket_key == bucket).values(
                window_start=instant if expired else row.window_start,
                attempts=1 if expired else row.attempts + 1,
            ))
    if not allowed:
        retry = max(1, int((row.window_start + window - instant).total_seconds()) + 1)
        raise HTTPException(429, '尝试次数过多，请稍后重试', headers={'Retry-After': str(retry)})


def limit_requests(request, login_name=None):
    # Never trust X-Forwarded-For from an arbitrary client in this local deployment.
    host = request.client.host if request.client else 'unknown'
    if login_name is None:
        consume_attempt('register-ip', host, 10, timedelta(hours=1))
    else:
        consume_attempt('login-ip', host, 60, LOGIN_WINDOW)
        consume_attempt('login-account', login_name, 10, LOGIN_WINDOW)


def issue_session(db, request, response, account_id):
    t = tables()
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    expires = now() + timedelta(seconds=SESSION_SECONDS)
    old = request_token(request)
    if old:
        db.execute(delete(t['auth_session']).where(t['auth_session'].c.token_hash == token_digest(old)))
    db.execute(delete(t['auth_session']).where(t['auth_session'].c.expires_at <= now()))
    db.execute(insert(t['auth_session']).values(token_hash=token_digest(token), account_id=account_id,
                                               csrf_token=csrf, expires_at=expires))
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, path='/api',
                        httponly=True, secure=secure_cookie(), samesite='lax')
    row = db.execute(select(t['account']).where(t['account'].c.id == account_id)).one()
    return {'account': account_view(row), 'csrf_token': csrf,
            'expires_at': expires.replace(tzinfo=timezone.utc).isoformat()}


@router.post('/auth/register', status_code=201, summary='注册并登录',
             **contracts.contract(contracts.Session, 409, 422, 429, created=True, write=True))
def register(payload: Registration, request: Request, response: Response):
    if payload.login_name in ('admin', 'administrator', 'root') or payload.login_name.startswith('system-'):
        raise HTTPException(422, '该用户名保留给系统使用，请选择其他用户名')
    limit_requests(request)
    encoded = password_hash(payload.password.get_secret_value())
    t = tables()
    try:
        with engine().begin() as db:
            account_id = db.execute(insert(t['account']).values(
                login_name=payload.login_name, role='USER', active=True,
            )).inserted_primary_key[0]
            db.execute(insert(t['account_credential']).values(account_id=account_id, password_hash=encoded))
            audit(db, 'AUTH_REGISTER', account_id, account_id)
            result = issue_session(db, request, response, account_id)
    except IntegrityError as error:
        if error.orig.args[0] != 1062:
            raise
        raise HTTPException(409, '用户名已被使用，请选择其他用户名') from None
    return result


@router.post('/auth/login', summary='登录',
             **contracts.contract(contracts.Session, 401, 422, 429, write=True))
def login(payload: Credentials, request: Request, response: Response):
    limit_requests(request, payload.login_name)
    t = tables()
    a, c = t['account'], t['account_credential']
    with engine().begin() as db:
        row = db.execute(select(a, c.c.password_hash).select_from(a.join(c))
                         .where(a.c.login_name == payload.login_name).with_for_update()).first()
        valid = verify_password(payload.password.get_secret_value(), row.password_hash if row else _DUMMY_HASH)
        if not row or not valid or not row.active:
            audit(db, 'AUTH_LOGIN', result='REJECTED')
            result = None
        else:
            result = issue_session(db, request, response, row.id)
            audit(db, 'AUTH_LOGIN', row.id, row.id)
    if result is None:
        raise HTTPException(401, '用户名或密码错误，或账号不可用')
    return result


@router.post('/auth/password', summary='修改本人密码并注销全部会话',
             **contracts.contract(contracts.Message, 422, 429, access='登录', write=True))
def change_password(payload: PasswordChange, response: Response, identity=Depends(require_csrf)):
    consume_attempt('password-change', str(identity.id), 5, LOGIN_WINDOW)
    current = payload.current_password.get_secret_value()
    new = payload.new_password.get_secret_value()
    t = tables()
    a, c, s = (t[name] for name in ('account', 'account_credential', 'auth_session'))
    with engine().begin() as db:
        # 与登录保持相同的加锁顺序。等待期间若已退出、停用或改密，旧会话不能再提交。
        stored = db.scalar(select(c.c.password_hash).select_from(a.join(c))
                           .where(a.c.id == identity.id, a.c.active.is_(True)).with_for_update())
        session = db.scalar(select(s.c.token_hash).where(
            s.c.account_id == identity.id, s.c.token_hash == identity.token_hash,
            s.c.expires_at > now()).with_for_update())
        if not stored or not session:
            raise HTTPException(401, '登录已失效，请重新登录')
        if not verify_password(current, stored):
            audit(db, 'AUTH_PASSWORD_CHANGE', identity.id, identity.id, result='REJECTED')
        else:
            if current == new:
                raise HTTPException(422, '新密码不能与当前密码相同')
            db.execute(update(c).where(c.c.account_id == identity.id).values(
                password_hash=password_hash(new), updated_at=now()))
            db.execute(delete(s).where(s.c.account_id == identity.id))
            audit(db, 'AUTH_PASSWORD_CHANGE', identity.id, identity.id)
            response.delete_cookie(COOKIE, path='/api', httponly=True, secure=secure_cookie(), samesite='lax')
            return {'message': '密码已修改，所有设备已退出登录'}
    raise HTTPException(422, '当前密码不正确')


@router.get('/auth/me', summary='读取当前会话',
            **contracts.contract(contracts.Session, access='登录'))
def me(identity=Depends(current_identity)):
    return {'account': account_view(identity), 'csrf_token': identity.csrf_token,
            'expires_at': identity.expires_at.replace(tzinfo=timezone.utc).isoformat()}


@router.post('/auth/logout', summary='退出登录',
             **contracts.contract(contracts.Message, access='登录', write=True))
def logout(response: Response, identity=Depends(require_csrf)):
    with engine().begin() as db:
        s = tables()['auth_session']
        db.execute(delete(s).where(s.c.token_hash == identity.token_hash))
        audit(db, 'AUTH_LOGOUT', identity.id, identity.id)
    response.delete_cookie(COOKIE, path='/api', httponly=True, secure=secure_cookie(), samesite='lax')
    return {'message': '已退出登录'}


@router.get('/me/portals', summary='本人授权列表',
            **contracts.contract(contracts.PortalList, access='登录'))
def my_portals(identity=Depends(current_identity), db=Depends(connection)):
    t = tables()
    p, s, a = (t[name] for name in ('scholar_portal', 'scholar', 'portal_authorization'))
    statement = select(p.c.id, p.c.scholar_id, s.c.name, p.c.public).select_from(p.join(s).join(a))
    # Administrator-wide access is checked explicitly; this list shows personal grants only.
    rows = db.execute(statement.where(a.c.account_id == identity.id).order_by(p.c.id)).all()
    if identity.role not in ('SCHOLAR', 'ADMIN'):
        rows = []
    return {'items': [{'id': str(row.id), 'scholar_id': str(row.scholar_id),
                       'name': row.name, 'public': bool(row.public)} for row in rows]}


@router.get('/me/portals/{portal_id}', summary='读取受控门户',
            **contracts.contract(contracts.EditablePortal, 403, 404, 422, access='门户授权或管理员'))
def private_portal(portal_id: int, identity=Depends(current_identity), db=Depends(connection)):
    return portal_view(portal_id, identity, db)


def portal_view(portal_id, identity, db):
    value = require_portal_access(portal_id, identity, db)
    s = tables()['scholar']
    person = db.execute(select(s).where(s.c.id == value.scholar_id)).one()
    return {'id': str(value.id), 'scholar_id': str(value.scholar_id), 'name': person.name,
            'public': bool(value.public), 'public_bio': value.public_bio, 'can_manage': True,
            'version': str(value.version), 'research_interests': person.research_interests or [],
            'homepage_url': person.homepage_url}


@router.get('/admin/accounts', summary='分页查询人工账号',
            **contracts.contract(contracts.Page[contracts.Account], 403, 422, access='管理员'))
def accounts(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
             q: str = Query('', max_length=40), active: bool | None = None,
             identity=Depends(require_admin), db=Depends(connection)):
    t = tables()
    a, c = t['account'], t['account_credential']
    conditions = []
    if q.strip():
        conditions.append(a.c.login_name.contains(q.strip().lower(), autoescape=True))
    if active is not None:
        conditions.append(a.c.active == active)
    rows = db.execute(select(a).select_from(a.join(c)).where(*conditions).order_by(a.c.id)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    total = db.execute(select(func.count()).select_from(a.join(c)).where(*conditions)).scalar_one()
    return {'items': [account_view(row) for row in rows], 'total': total, 'page': page, 'page_size': page_size}


@router.patch('/admin/accounts/{account_id}/status', summary='更新账号启停状态',
              **contracts.contract(contracts.Account, 404, 409, 422, access='管理员', write=True))
def account_status(account_id: int, payload: AccountStatus, identity=Depends(require_csrf),
                   admin=Depends(require_admin)):
    t = tables()
    a, c, s = (t[name] for name in ('account', 'account_credential', 'auth_session'))
    with engine().begin() as db:
        row = db.execute(select(a).select_from(a.join(c)).where(a.c.id == account_id).with_for_update()).first()
        if not row:
            raise HTTPException(404, '账号不存在')
        if row.role == 'ADMIN':
            raise HTTPException(409, '管理员账号不能通过此入口停用或启用')
        if row.active != payload.active:
            db.execute(update(a).where(a.c.id == account_id).values(active=payload.active))
            if not payload.active:
                db.execute(delete(s).where(s.c.account_id == account_id))
            audit(db, 'ACCOUNT_ENABLED' if payload.active else 'ACCOUNT_DISABLED', identity.id, account_id,
                  reason=payload.reason)
        result = db.execute(select(a).where(a.c.id == account_id)).one()
    return account_view(result)


def create_initial_admin(login_name, password):
    """Only a local operator can bootstrap; no password argument or default account."""
    payload = Registration(login_name=login_name, password=password)
    t = tables()
    lock_name = 'aasp-admin-' + hashlib.sha256(database_url().database.encode()).hexdigest()[:32]
    with engine().connect() as db:
        acquired = db.execute(text('SELECT GET_LOCK(:name, 10)'), {'name': lock_name}).scalar_one()
        db.commit()
        if acquired != 1:
            raise ValueError('管理员初始化正在进行，请稍后重试')
        try:
            with db.begin():
                a, c = t['account'], t['account_credential']
                if db.execute(select(a.c.id).select_from(a.join(c)).where(a.c.role == 'ADMIN')).first():
                    raise ValueError('已存在管理员，初始化命令不会重复创建或提升其他账号权限')
                encoded = password_hash(payload.password.get_secret_value())
                account_id = db.execute(insert(a).values(
                    login_name=payload.login_name, role='ADMIN', active=True,
                )).inserted_primary_key[0]
                db.execute(insert(c).values(account_id=account_id, password_hash=encoded))
                audit(db, 'ADMIN_INITIALIZED', account_id, account_id)
        except IntegrityError as error:
            if error.orig.args[0] != 1062:
                raise
            raise ValueError('该用户名已存在，请使用其他用户名；已有账号不会被提升权限') from None
        finally:
            db.execute(text('SELECT RELEASE_LOCK(:name)'), {'name': lock_name})
            db.commit()
    return str(account_id)
