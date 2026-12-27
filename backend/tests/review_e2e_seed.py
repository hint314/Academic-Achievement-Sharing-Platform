"""仅供临时库使用。复用后端复核夹具，独立于认领审批。"""
from sqlalchemy import select, update
from app import collect, db
from factories import create_account
from test_reviews import create_duplicate, create_source_change


def seed(folder):
    collect.ROOT = folder / 'backend'
    duplicate = create_duplicate(folder / 'duplicate')[2]
    change = create_source_change(folder / 'change')[2]
    return dict(accounts=[create_account(role) for role in ('ADMIN', 'ADMIN', 'USER')],
                ids=[int(row['etl_result_id']) for row in (duplicate, change)])


def advance_pending(review_id):
    # 仅改变第二条待审记录的版本，模拟核对期间的外部修订，不代替审批写入。
    t = db.tables()['etl_record_result']
    with db.engine().begin() as conn:
        result = conn.execute(update(t).where(t.c.id == review_id, t.c.version == 1,
                              t.c.status == 'REVIEW_REQUIRED').values(version=2))
        assert result.rowcount == 1


def verify(data):
    t = db.tables()
    audit, command = t['audit_log'], t['review_command']
    with db.engine().connect() as conn:
        logs = conn.execute(select(audit).where(audit.c.entity_type == 'etl_review')
                            .order_by(audit.c.id)).all()
        commands = conn.execute(select(command).order_by(command.c.review_id)).all()
    assert len(logs) == len(commands) == 2
    for i, (action, status, version) in enumerate([('APPROVE', 'PASSED', 2), ('REJECT', 'REJECTED', 3)]):
        row, cmd = logs[i], commands[i]
        assert row.entity_id == cmd.review_id == data['ids'][i]
        assert row.actor_id == cmd.actor_id == int(data['accounts'][i]['id'])
        assert row.action == 'ETL_REVIEW_' + action and row.result == 'SUCCESS'
        assert row.details['status'] == cmd.result_status == status
        assert row.details['version'] == str(version) and cmd.result_version == version
    return [{'action': r.action, 'status': r.details['status'], 'version': r.details['version']} for r in logs]
