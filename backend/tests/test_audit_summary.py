"""第三阶段审计汇总与管理员分页明细对账。"""
import json
from collections import Counter
from datetime import datetime

import pytest
from sqlalchemy import delete, func, insert, select

from app import auth, db
from app.audit_summary import main
from factories import create_account, login

START = '2020-01-01T18:00:00+08:00'
END = '2020-01-01T11:00:00Z'
ARGS = ['--start-at', START, '--end-at', END]
PATH = '/api/admin/audit-logs'


def record(time, action, result):
    return dict(created_at=datetime.fromisoformat('2020-01-01T' + time), action=action,
                result=result, entity_type='account', trace_id='private-trace',
                details={'raw': 'private-material', 'password': 'private-password'})


def check_report(client, monkeypatch, capsys):
    token = client.cookies.get(auth.COOKIE)
    monkeypatch.setenv('AASP_AUDIT_SESSION', token)
    log = db.tables()['audit_log']
    with db.engine().connect() as conn:
        count = conn.scalar(select(func.count()).select_from(log))
    assert main(ARGS) == 0
    out, err = capsys.readouterr()
    assert not err and 'private-' not in out and token not in out
    report = json.loads(out)
    with db.engine().connect() as conn:
        assert conn.scalar(select(func.count()).select_from(log)) == count

    details = []
    for page in range(1, report['total'] // 100 + 2):
        params = dict(start_at=START, end_at=END, page=page, page_size=100)
        data = client.get(PATH, params=params).json()
        assert data['total'] == report['total']
        details.extend(data['items'])
    assert len(details) == report['total']
    expected = Counter((row['action'], row['result']) for row in details)
    assert {(g['action'], g['result']): g['count'] for g in report['groups']} == expected
    return report


def test_boundaries(admin_client, monkeypatch, capsys):
    with db.engine().begin() as conn:
        conn.execute(insert(db.tables()['audit_log']), [
            record('09:59', 'LOGIN', 'FAILED'), record('10:00', 'LOGIN', 'SUCCESS'),
            record('10:30', 'IMPORT', 'FAILED'), record('11:00', 'LOGIN', 'FAILED'),
        ])
    assert check_report(admin_client, monkeypatch, capsys) == {
        'start_at': '2020-01-01T10:00:00+00:00', 'end_at': '2020-01-01T11:00:00+00:00',
        'total': 2, 'failed': 1, 'rejected': 0,
        'groups': [{'action': 'IMPORT', 'result': 'FAILED', 'count': 1},
                   {'action': 'LOGIN', 'result': 'SUCCESS', 'count': 1}],
    }


def test_empty_and_multiple_pages(fresh_mysql, client, monkeypatch, capsys):
    login(client, create_account(role='ADMIN'))
    log = db.tables()['audit_log']
    with db.engine().begin() as conn:
        conn.execute(delete(log))
    empty = check_report(client, monkeypatch, capsys)
    assert empty['groups'] == [] and empty['total'] == empty['failed'] == empty['rejected'] == 0
    with db.engine().begin() as conn:
        conn.execute(insert(log), [record('09:59', 'LOGIN', 'FAILED')])
    assert check_report(client, monkeypatch, capsys) == empty
    with db.engine().begin() as conn:
        conn.execute(insert(log), [
            record('10:30', action, result)
            for action in ('IMPORT', 'LOGIN')
            for result in ('SUCCESS', 'FAILED', 'REJECTED') for _ in range(35)
        ])
    report = check_report(client, monkeypatch, capsys)
    assert report['total'] == 210 and report['failed'] == report['rejected'] == 70


def test_access(client, monkeypatch, capsys):
    login(client, create_account())
    for token in ('', 'x' * 43, client.cookies.get(auth.COOKIE)):
        monkeypatch.setenv('AASP_AUDIT_SESSION', token)
        assert main(ARGS) == 1
        out, err = capsys.readouterr()
        assert not out and err and (not token or token not in err)


@pytest.mark.parametrize('start,end', [
    (END, END), (END, START), ('1234567890', END), ('2020-01-01T10:00', END),
    (START, '2020-02-30T11:00Z'), ('1000-01-01T00:00+08:00', END),
])
def test_bad_time(start, end, capsys):
    with pytest.raises(SystemExit) as error:
        main(['--start-at', start, '--end-at', end])
    assert error.value.code == 2 and not capsys.readouterr().out
