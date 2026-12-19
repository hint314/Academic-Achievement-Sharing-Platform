import hashlib
import json
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, update

from app import batch_import, collect, db, quality

EXAMPLES = Path(__file__).resolve().parents[2] / 'docs' / 'examples'
pytestmark = pytest.mark.usefixtures('isolated_mysql_module')


@pytest.fixture(autouse=True)
def raw_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(collect, 'ROOT', tmp_path / 'backend')
    return tmp_path


def sample_work(**fields):
    return {'id': f'https://openalex.org/W{uuid.uuid4().int}', 'title': '离线导入模拟论文',
            'type': 'article', 'publication_year': 2025, 'synthetic': True,
            'primary_topic': {'id': 'https://openalex.org/T9900000001', 'display_name': '模拟领域'}, **fields}


def write_batch(directory, rows, **fields):
    metadata = json.loads((EXAMPLES / 'manifest.json').read_text(encoding='utf-8'))
    metadata.update(batch_id=uuid.uuid4().hex, count=len(rows))
    metadata.update(fields)
    manifest = directory / 'manifest.json'
    manifest.write_text(json.dumps(metadata), encoding='utf-8')
    (directory / 'records.jsonl').write_text('\n'.join(
        row if isinstance(row, str) else json.dumps(row) for row in rows
    ) + ('\n' if rows else ''), encoding='utf-8')
    return manifest


def test_sample_replay_and_audit_references(raw_folder):
    first = batch_import.import_batch(EXAMPLES / 'manifest.json')
    repeat = batch_import.import_batch(EXAMPLES / 'manifest.json')
    assert first['progress'] == {'published': 1, 'unchanged': 1, 'review_required': 1, 'failed': 0}
    assert repeat['progress'] == {'published': 0, 'unchanged': 3, 'review_required': 0, 'failed': 0}
    assert first['task_id'] != repeat['task_id']
    published, duplicate, review = first['rows']
    assert published['source_revision_id'] == duplicate['source_revision_id']
    assert published['line'] == 1 and duplicate['line'] == 2 and review['line'] == 3
    assert review['issues'] == ['CLASSIFICATION_REQUIRED']
    assert review['etl_result_id'] == repeat['rows'][2]['etl_result_id']
    assert json.loads((raw_folder / review['raw_object_key']).read_text(encoding='utf-8'))['id'] == review['external_id']

    t = db.tables()
    task, raw, revision, etl = (t[name] for name in ('ingestion_task', 'source_record', 'source_record_revision', 'etl_record_result'))
    with db.engine().connect() as connection:
        stored = connection.execute(select(task).where(task.c.id == int(first['task_id']))).one()
        assert stored.progress == first['progress'] and stored.checkpoint['rows'] == first['rows']
        assert stored.parameters['file_sha256'] == first['file_sha256']
        assert connection.scalar(select(etl.c.status).where(etl.c.id == int(review['etl_result_id']))) == 'REVIEW_REQUIRED'
        assert connection.scalar(select(func.count()).select_from(revision).where(
            revision.c.source_record_id.in_([int(published['source_record_id']), int(review['source_record_id'])])
        )) == 2
        assert connection.scalar(select(func.count()).select_from(raw).where(
            raw.c.external_id.in_([published['external_id'], review['external_id']])
        )) == 2
        achievement = t['achievement']
        assert connection.scalar(select(achievement.c.synthetic).where(
            achievement.c.title == '模拟论文:图检索'
        )) == 1


def test_bad_rows_are_reported_and_next_row_is_imported(tmp_path, monkeypatch, capsys):
    work = sample_work()
    manifest = write_batch(tmp_path, ['{', [], sample_work(title=['bad type']),
                                      sample_work(id='https://openalex.org/Winvalid'), work])
    monkeypatch.setattr(sys, 'argv', ['batch_import', str(manifest)])
    assert batch_import.main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report['progress'] == {'published': 1, 'unchanged': 0, 'review_required': 0, 'failed': 4}
    assert [(row['line'], row['issues']) for row in report['rows'][:4]] == [
        (1, ['INVALID_JSON']), (2, ['RECORD_NOT_OBJECT']), (3, ['RECORD_INVALID']),
        (4, ['INVALID_SOURCE_ID']),
    ]
    raw = db.tables()['source_record']
    failed_id = report['rows'][2]['external_id']
    with db.engine().connect() as connection:
        assert connection.scalar(select(raw.c.id).where(raw.c.external_id == failed_id)) is None
        assert connection.scalar(select(raw.c.id).where(raw.c.external_id == work['id'])) is not None


@pytest.mark.parametrize(('rows', 'manifest_fields', 'error'), [
    ([sample_work()], {'count': 2}, '实际有 1 行'),
    ([sample_work(synthetic=False)], {}, '模拟标记'),
    ([sample_work(id='https://dblp.org/rec/test/foreign-source')], {}, '来源与清单不一致'),
])
def test_rejects_inconsistent_batches_before_connecting(tmp_path, monkeypatch, rows, manifest_fields, error):
    manifest = write_batch(tmp_path, rows, **manifest_fields)
    monkeypatch.setattr(batch_import, 'engine', lambda: pytest.fail('校验失败不应连接数据库'))
    with pytest.raises(batch_import.BatchInputError, match=error):
        batch_import.import_batch(manifest)


def test_synthetic_batch_rejects_development_schema(monkeypatch):
    monkeypatch.setattr(batch_import, 'engine', lambda: SimpleNamespace(url=SimpleNamespace(database='aasp_local')))
    with pytest.raises(batch_import.BatchInputError, match='隔离测试库'):
        batch_import.import_batch(EXAMPLES / 'manifest.json')


@pytest.mark.parametrize('case', ['changed', 'bom', 'null_digest'])
def test_batch_integrity_before_connecting(tmp_path, monkeypatch, case):
    work = sample_work()
    path = write_batch(tmp_path, [work])
    data = tmp_path / 'records.jsonl'
    manifest = json.loads(path.read_bytes())
    if case == 'bom':
        data.write_bytes(b'\xef\xbb\xbf' + data.read_bytes())
    else:
        manifest['sha256'] = hashlib.sha256(data.read_bytes()).hexdigest() if case == 'changed' else None
        path.write_text(json.dumps(manifest), encoding='utf-8')
        data.write_bytes(data.read_bytes().replace(b'2025', b'2024'))
    monkeypatch.setattr(batch_import, 'engine', lambda: pytest.fail('批次异常仍然尝试连接数据库'))
    with pytest.raises(batch_import.BatchInputError, match='BOM|SHA-256'):
        batch_import.import_batch(path)


def test_invalid_json_numbers_and_unicode_match_quality(tmp_path):
    rows = [json.dumps(sample_work())[:-1] + r', "extra": 1e999}',
            json.dumps(sample_work())[:-1] + r', "extra": "\ud800"}', sample_work()]
    report = batch_import.import_batch(write_batch(tmp_path, rows))
    assert [row['issues'] for row in report['rows']] == [['INVALID_JSON'], ['INVALID_JSON'], []]
    assert report['progress']['published'] == 1


def test_malformed_metadata_matches_offline_quality(tmp_path):
    path = write_batch(tmp_path, [sample_work(authorships=[{'institutions': [None]}]),
                                  sample_work(title=['错误类型']), sample_work()])
    receipt = batch_import.import_batch(path)
    assert [r['status'] for r in receipt['rows']] == ['failed', 'failed', 'published']
    report = tmp_path / 'receipt.json'
    report.write_text(json.dumps(receipt), encoding='utf-8')
    output = tmp_path / 'cleaned'
    quality.run_batch(path, output, 2026, report)
    result = json.loads((output / 'reconciliation.json').read_bytes())
    assert result['comparison'] == {'MATCH': 3}
    assert [r['quality_issues'] for r in result['rows']] == [['RECORD_INVALID'], ['RECORD_INVALID'], []]


def test_repeated_affiliations_do_not_rollback_batch(tmp_path):
    inst = {'id': 'https://openalex.org/I900001', 'display_name': '模拟机构'}
    authors = [{'author': {'id': f'https://openalex.org/A90000{i}', 'display_name': f'模拟作者{i}'},
                'institutions': [inst, inst]} for i in (1, 2)]
    manifest = write_batch(tmp_path, [sample_work(authorships=authors), sample_work()])
    assert batch_import.import_batch(manifest)['progress']['published'] == 2
    assert batch_import.import_batch(manifest)['progress']['unchanged'] == 2
    t = db.tables()
    link, org = t['contribution_institution'], t['institution']
    with db.engine().connect() as conn:
        assert conn.scalar(select(func.count()).select_from(link.join(org)).where(
            org.c.external_key == inst['id'])) == 2


def test_changed_source_preserves_published_version_and_replays(tmp_path):
    original = sample_work()
    changed = {**original, 'title': '来源后来修改的标题'}
    manifest = write_batch(tmp_path, [original, changed, original])
    first = batch_import.import_batch(manifest)
    repeat = batch_import.import_batch(manifest)
    assert [row['status'] for row in first['rows']] == ['published', 'review_required', 'unchanged']
    assert first['rows'][1]['issues'] == ['SOURCE_CHANGED_REVIEW_REQUIRED']
    assert repeat['progress']['unchanged'] == 3
    t = db.tables()
    with db.engine().connect() as connection:
        assert connection.scalar(select(t['achievement'].c.title).where(
            t['achievement'].c.id == t['achievement_source'].c.achievement_id,
            t['achievement_source'].c.source_record_id == int(first['rows'][0]['source_record_id']),
        )) == original['title']


def test_two_concurrent_imports_reconcile_once(tmp_path):
    manifest = write_batch(tmp_path, [sample_work()])
    with ThreadPoolExecutor(max_workers=2) as executor:
        reports = list(executor.map(batch_import.import_batch, [manifest, manifest]))
    assert sorted(report['rows'][0]['status'] for report in reports) == ['published', 'unchanged']
    assert reports[0]['rows'][0]['source_revision_id'] == reports[1]['rows'][0]['source_revision_id']


def test_fatal_error_rolls_back_batch(tmp_path, monkeypatch):
    rows = [sample_work(), sample_work()]
    manifest = write_batch(tmp_path, rows)
    original = collect.import_record

    def interrupt(connection, tables, work, *args, **kwargs):
        if work['id'] == rows[1]['id']:
            raise RuntimeError('模拟数据库中断')
        return original(connection, tables, work, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(collect, 'import_record', interrupt)
        with pytest.raises(RuntimeError, match='模拟数据库中断'):
            batch_import.import_batch(manifest)

    raw = db.tables()['source_record']
    with db.engine().connect() as connection:
        assert connection.scalar(select(func.count()).select_from(raw).where(
            raw.c.external_id.in_([row['id'] for row in rows])
        )) == 0
    assert batch_import.import_batch(manifest)['progress']['published'] == 2


def test_dblp_uses_source_policy_and_preserves_raw_evidence(tmp_path, raw_folder):
    raw_hit = {'info': {'key': f'journals/test/{uuid.uuid4().hex}'}}
    work = {'id': 'https://dblp.org/rec/' + raw_hit['info']['key'], 'title': 'DBLP 模拟论文',
            'type': 'article', 'publication_year': 2025, '_raw_record': raw_hit, 'synthetic': True}
    manifest = write_batch(tmp_path, [work], source='dblp')
    t = db.tables()
    source = t['data_source']
    with db.engine().begin() as connection:
        _, source_id = collect.ensure_context(connection, t, 'dblp')
        connection.execute(update(source).where(source.c.id == source_id).values(license_status='DENIED'))
    try:
        with pytest.raises(RuntimeError, match='license is not approved'):
            batch_import.import_batch(manifest)
    finally:
        with db.engine().begin() as connection:
            connection.execute(update(source).where(source.c.id == source_id).values(license_status='APPROVED'))
    row = batch_import.import_batch(manifest)['rows'][0]
    assert row['status'] == 'published'
    assert json.loads((raw_folder / row['raw_object_key']).read_text(encoding='utf-8')) == raw_hit


def test_same_doi_across_sources_preserves_first_publication(tmp_path):
    doi = f'10.1234/{uuid.uuid4().hex}'
    openalex = sample_work(doi=f'https://doi.org/{doi.upper()}')
    first = batch_import.import_batch(write_batch(tmp_path, [openalex]))['rows'][0]
    dblp = {'id': f'https://dblp.org/rec/test/{uuid.uuid4().hex}', 'title': '另一来源的同一论文',
            'type': 'article', 'publication_year': 2025, 'doi': doi, 'synthetic': True}
    candidate = batch_import.import_batch(write_batch(tmp_path, [dblp], source='dblp'))['rows'][0]

    assert first['status'] == 'published'
    assert candidate['status'] == 'review_required'
    assert candidate['issues'] == ['CANDIDATE_DUPLICATE']
    assert candidate['source_record_id'] != first['source_record_id']
    t = db.tables()
    achievement, etl = t['achievement'], t['etl_record_result']
    with db.engine().connect() as connection:
        published = connection.execute(select(achievement.c.id, achievement.c.title).where(
            achievement.c.canonical_key == doi
        )).one()
        assert published.title == openalex['title']
        assert connection.scalar(select(etl.c.achievement_id).where(
            etl.c.id == int(candidate['etl_result_id'])
        )) == published.id
