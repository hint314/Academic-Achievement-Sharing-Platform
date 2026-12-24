"""使用现有管理员会话只读汇总审计日志。"""
import argparse
import json
import os
import re
import sys
from getpass import getpass

from fastapi import HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from . import auth, db
from .audit_query import parse_time, window_conditions


def summarize(conn, token, start, end):
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        raise HTTPException(401, '请提供有效会话')
    cookie = f'{auth.COOKIE}={token}'.encode('ascii')
    request = Request({'type': 'http', 'headers': [(b'cookie', cookie)]})
    auth.require_admin(auth.current_identity(request, conn))

    log = db.tables()['audit_log'].c
    query = (select(log.action, log.result, func.count().label('count'))
             .where(*window_conditions(log, start, end))
             .group_by(log.action, log.result).order_by(log.action, log.result))
    groups = [dict(row) for row in conn.execute(query).mappings()]
    return {
        'start_at': start.isoformat(), 'end_at': end.isoformat(),
        'total': sum(row['count'] for row in groups),
        'failed': sum(row['count'] for row in groups if row['result'] == 'FAILED'),
        'rejected': sum(row['count'] for row in groups if row['result'] == 'REJECTED'),
        'groups': groups,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start-at', required=True, type=parse_time, help='含起点，带时区的 ISO 8601 时间')
    parser.add_argument('--end-at', required=True, type=parse_time, help='不含终点，带时区的 ISO 8601 时间')
    args = parser.parse_args(argv)
    if args.start_at >= args.end_at:
        parser.error('起始时间必须早于结束时间')

    token = os.environ.get('AASP_AUDIT_SESSION')
    if token is None and sys.stdin.isatty():
        token = getpass('管理员 aasp_session（输入隐藏）: ')
    if not token:
        print('缺少管理员会话', file=sys.stderr)
        return 1
    try:
        with db.engine().connect() as conn:
            report = summarize(conn, token, args.start_at, args.end_at)
    except HTTPException as exc:
        print(exc.detail, file=sys.stderr)
        return 1
    except (SQLAlchemyError, RuntimeError, ValueError, KeyError):
        print('无法读取审计数据，请检查数据库配置、权限和表结构', file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
