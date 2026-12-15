"""MySQL connection and versioned migrations for the existing A-1.2 model."""
import hashlib
import os
import re
from functools import lru_cache
from pathlib import Path

from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]


def load_environment():
    path = ROOT.parent / '.env'
    if path.exists():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            if line.strip() and not line.lstrip().startswith('#'):
                key, separator, value = line.partition('=')
                if separator:
                    os.environ.setdefault(key.strip(), value.strip())


def database_url():
    load_environment()
    value = os.getenv('DATABASE_URL')
    if not value:
        raise RuntimeError('DATABASE_URL is required. Run scripts/start-local.cmd first.')
    return make_url(value)


@lru_cache
def engine():
    return create_engine(database_url(), pool_pre_ping=True, hide_parameters=True, connect_args={
        'connect_timeout': 5, 'init_command': "SET time_zone = '+00:00'",
    })


@lru_cache
def tables():
    metadata = MetaData()
    metadata.reflect(bind=engine())
    return metadata.tables


def connection():
    with engine().connect() as value:
        yield value


def migrate():
    url = database_url()
    if not url.database or not re.fullmatch(r'[a-zA-Z0-9_]+', url.database):
        raise ValueError('Invalid database name')
    admin = create_engine(url.set(database=''), isolation_level='AUTOCOMMIT')
    with admin.connect() as connection:
        connection.exec_driver_sql(
            f'CREATE DATABASE IF NOT EXISTS `{url.database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci'
        )
    admin.dispose()
    with engine().begin() as connection:
        connection.exec_driver_sql(
            'CREATE TABLE IF NOT EXISTS schema_migration '
            '(name VARCHAR(100) PRIMARY KEY, checksum CHAR(64) NOT NULL, '
            'applied_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)) ENGINE=InnoDB'
        )
        applied = dict(connection.exec_driver_sql(
            'SELECT name, checksum FROM schema_migration'
        ).all())
        for path, contents, checksum in pending_migrations(ROOT / 'migrations', applied):
            # These repository-controlled DDL files contain no routines or semicolons in literals.
            statements = re.sub(r'^\s*--.*$', '', contents, flags=re.MULTILINE).split(';')
            for statement in statements:
                if statement.strip():
                    connection.exec_driver_sql(statement)
            connection.execute(
                text('INSERT INTO schema_migration(name,checksum) VALUES(:name,:checksum)'),
                {'name': path.name, 'checksum': checksum},
            )
    tables.cache_clear()


def pending_migrations(directory, applied):
    """执行首条 DDL 前检查完整历史，避免发现冲突时已部分改表。"""
    pending = []
    seen = set()
    missing = set(applied)
    for path in sorted(directory.glob('*.sql')):
        match = re.fullmatch(r'(00[1-4]|1(?:0[1-9]|1[01])_[0-9]{2})_.+\.sql', path.name)
        if not match or match[1].endswith('_00'):
            raise ValueError(f'Invalid migration name: {path.name}')
        if match[1] in seen:
            raise ValueError(f'Duplicate migration number: {match[1]}')
        seen.add(match[1])
        contents = path.read_text(encoding='utf-8-sig')
        checksum = hashlib.sha256(contents.encode()).hexdigest()
        if path.name in applied:
            missing.remove(path.name)
            if applied[path.name] != checksum:
                raise RuntimeError(f'Applied migration was modified: {path.name}')
        else:
            pending.append((path, contents, checksum))
    if missing:
        raise RuntimeError(f'Applied migration files missing: {sorted(missing)}')
    return pending
