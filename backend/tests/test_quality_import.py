"""用实际批量导入回执验证清洗对账。只在隔离 MySQL 中运行。"""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import select

from app import batch_import, collect, db, quality

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / 'docs' / 'examples'
pytestmark = pytest.mark.usefixtures('isolated_mysql_module')


def reconcile_import(manifest, tmp_path, cycle):
    receipt = batch_import.import_batch(manifest)
    report = tmp_path / f'import-{cycle}.json'
    report.write_text(json.dumps(receipt), encoding='utf-8')
    output = tmp_path / f'quality-{cycle}'
    quality.run_batch(manifest, output, 2026, report)
    result = json.loads((output / 'reconciliation.json').read_bytes())
    assert result['import_run_id'] == receipt['run_id']
    assert result['file_sha256'] == receipt['file_sha256']
    assert result['import_progress'] == receipt['progress']
    return result


def test_reconcile_real_import_and_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, 'ROOT', tmp_path / 'backend')
    manifest = EXAMPLES / 'manifest.json'
    first = reconcile_import(manifest, tmp_path, 1)
    replay = reconcile_import(manifest, tmp_path, 2)
    assert [row['line'] for row in first['rows']] == [1, 2, 3]
    assert [row['result'] for row in first['rows']] == ['MATCH', 'UNCHANGED', 'MATCH']
    assert replay['comparison'] == {'UNCHANGED': 3}
    assert replay['rows'][2]['import_issues'] == ['CLASSIFICATION_REQUIRED']
    for name in ('cleaned.jsonl', 'issues.jsonl', 'quality-report.json'):
        assert (tmp_path / 'quality-1' / name).read_bytes() == (tmp_path / 'quality-2' / name).read_bytes()


def test_stage2_analysis_preserves_import_decisions(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, 'ROOT', tmp_path / 'backend')
    sample = tmp_path / 'stage2'
    subprocess.run([sys.executable, ROOT / 'scripts/p05_sample.py', '--stage2', sample], check=True)
    first = reconcile_import(sample / 'manifest.json', tmp_path, 1)
    again = reconcile_import(sample / 'manifest.json', tmp_path, 2)
    assert first['import_progress'] == dict(published=4, unchanged=0, review_required=5, failed=1)
    assert first['rows'][4]['result'] == 'MATCH'
    assert 'DIFFERENT' not in first['comparison']
    assert again['comparison'] == {'UNCHANGED': 9, 'MATCH': 1}
    for name in ('analysis.json', 'analysis.jsonl'):
        assert (tmp_path / 'quality-1' / name).read_bytes() == (tmp_path / 'quality-2' / name).read_bytes()


def test_quality_blocks_invalid_publications_and_preserves_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, 'ROOT', tmp_path / 'backend')
    directory = tmp_path / 'sample'
    subprocess.run([sys.executable, ROOT / 'scripts' / 'p05_sample.py', directory], check=True)
    manifest = directory / 'manifest.json'
    original = (directory / 'records.jsonl').read_bytes()
    first = reconcile_import(manifest, tmp_path, 1)
    replay = reconcile_import(manifest, tmp_path, 2)
    assert (directory / 'records.jsonl').read_bytes() == original
    assert first['import_progress'] == dict(published=3, unchanged=1, review_required=8, failed=5)
    assert first['comparison'] == {'MATCH': 10, 'UNCHANGED': 1, 'RULE_MAPPING': 6}
    assert replay['comparison'] == {'MATCH': 5, 'UNCHANGED': 12}
    assert [row['import_status'] for row in first['rows'][7:10]] == ['review_required'] * 3
    for result in (first, replay):
        assert result['total'] == 17
        assert result['progress'] == {'PASSED': 4, 'REVIEW_REQUIRED': 3, 'ISOLATED': 5, 'REJECTED': 5}
        for row, issue in zip(result['rows'][7:10], ('DATE_INVALID', 'URL_INVALID', 'SENSITIVE_FIELD'), strict=True):
            assert row['import_issues'] == row['quality_issues'] == [issue]
    receipt = json.loads((tmp_path / 'import-1.json').read_bytes())
    t = db.tables()
    etl, links = t['etl_record_result'], t['achievement_source']
    with db.engine().connect() as conn:
        for row in receipt['rows'][7:10]:
            result = conn.execute(select(etl).where(etl.c.id == int(row['etl_result_id']))).one()
            assert result.status == 'REVIEW_REQUIRED' and result.achievement_id is None
            assert 'synthetic@example.invalid' not in str(result.normalized_payload)
            assert conn.scalar(select(links.c.achievement_id).where(
                links.c.source_record_id == int(row['source_record_id']))) is None
        title = conn.scalar(select(t['achievement'].c.title).join(links).where(
            links.c.source_record_id == int(receipt['rows'][0]['source_record_id'])))
        assert title == 'FAST 检索'
    raw = json.loads((tmp_path / receipt['rows'][0]['raw_object_key']).read_bytes())
    assert raw == json.loads(original.splitlines()[0])
    assert 'synthetic@example.invalid' not in str(receipt)
    for output in tmp_path.glob('quality-*/*'):
        assert b'synthetic@example.invalid' not in output.read_bytes()
