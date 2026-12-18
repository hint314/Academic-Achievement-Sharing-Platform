"""用实际批量导入回执验证清洗对账。只在隔离 MySQL 中运行。"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app import batch_import, collect, quality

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


def test_quality_differences_survive_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, 'ROOT', tmp_path / 'backend')
    directory = tmp_path / 'sample'
    subprocess.run([sys.executable, ROOT / 'scripts' / 'p05_sample.py', directory], check=True)
    manifest = directory / 'manifest.json'
    original = (directory / 'records.jsonl').read_bytes()
    first = reconcile_import(manifest, tmp_path, 1)
    replay = reconcile_import(manifest, tmp_path, 2)
    assert (directory / 'records.jsonl').read_bytes() == original
    assert first['comparison'] == {'MATCH': 9, 'UNCHANGED': 1, 'RULE_MAPPING': 4, 'DIFFERENT': 3}
    assert replay['comparison'] == {'MATCH': 5, 'UNCHANGED': 9, 'DIFFERENT': 3}
    for result in (first, replay):
        assert result['total'] == 17
        assert result['progress'] == {'PASSED': 4, 'REVIEW_REQUIRED': 3, 'ISOLATED': 5, 'REJECTED': 5}
        assert {row['line']: row['quality_issues'] for row in result['rows'] if row['result'] == 'DIFFERENT'} == {
            8: ['DATE_INVALID'], 9: ['URL_INVALID'], 10: ['SENSITIVE_FIELD'],
        }
    for output in tmp_path.glob('quality-*/*'):
        assert b'synthetic@example.invalid' not in output.read_bytes()
