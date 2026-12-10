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
        for path in sorted((ROOT / 'migrations').glob('*.sql')):
            contents = path.read_text(encoding='utf-8-sig')
            checksum = hashlib.sha256(contents.encode()).hexdigest()
            previous = connection.execute(
                text('SELECT checksum FROM schema_migration WHERE name=:name'), {'name': path.name}
            ).scalar()
            if previous:
                if previous != checksum:
                    raise RuntimeError(f'Applied migration was modified: {path.name}')
                continue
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
