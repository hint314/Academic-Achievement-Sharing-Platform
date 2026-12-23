"""二阶段离线分析的样本、边界、兼容性与重复执行验证。"""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from app.quality import clean_record, process_line, run_batch
from app.quality_analysis import Analysis

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / 'docs/examples'
PAPER = json.loads((EXAMPLES / 'records.jsonl').read_bytes().splitlines()[0])


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


class AnalysisTests(unittest.TestCase):
    def test_stage2_demo_is_reproducible_and_preserves_originals(self):
        source = EXAMPLES / 'records.jsonl'
        original = source.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            first, repeat = Path(tmp) / 'first', Path(tmp) / 'repeat'
            for output in (first, repeat):
                subprocess.run([sys.executable, '-X', 'utf8', '-S', ROOT / 'scripts/p05_demo.py',
                                '--stage2', '--output', output], capture_output=True, check=True)
            self.assertEqual(original, source.read_bytes())
            for path in first.rglob('*'):
                if path.is_file():
                    self.assertEqual(path.read_bytes(), (repeat / path.relative_to(first)).read_bytes())
            batch = first / 'batch-001'
            stats = read(batch / 'analysis.json')
            raw = (first / 'sample/records.jsonl').read_bytes()
            self.assertEqual(stats['file_sha256'], hashlib.sha256(raw).hexdigest())
            self.assertEqual(stats['progress'], dict(PASSED=4, REVIEW_REQUIRED=2, ISOLATED=3, REJECTED=1))
            self.assertEqual((stats['total'], stats['affected'], stats['unaffected']), (10, 8, 2))
            self.assertEqual(stats['by_year'], {'2024': 1, '2025': 5, 'INVALID': 2, 'UNKNOWN': 1, 'REJECTED': 1})
            self.assertEqual(stats['by_field'], {'OA:T9900000001': 6, 'OA:T9950000002': 1,
                                                'INVALID': 1, 'UNKNOWN': 1, 'REJECTED': 1})
            self.assertEqual(stats['issue_counts']['DUPLICATE_AUTHOR'], 2)
            details = rows(batch / 'analysis.jsonl')
            self.assertEqual([r['line'] for r in details], list(range(1, 11)))
            self.assertEqual([r['issues'] for r in details], [
                [], ['TITLE_MISSING'], ['AUTHORS_MISSING', 'YEAR_MISSING'], ['DATE_INVALID'],
                ['DUPLICATE_AUTHOR'], ['CLASSIFICATION_REQUIRED'],
                ['CLASSIFICATION_INVALID', 'CLASSIFICATION_REQUIRED'],
                ['DATE_INVALID', 'DUPLICATE_AUTHOR', 'TITLE_MISSING'], ['INVALID_JSON'], [],
            ])
            self.assertEqual(details[9]['year'], '2024')
            self.assertEqual(rows(batch / 'issues.jsonl')[4]['issues'], [])
            self.assertEqual(len(rows(batch / 'cleaned.jsonl')[4]['record']['authorships']), 3)
            report = (first / 'quality-analysis.md').read_text(encoding='utf-8')
            self.assertIn('| batch-001 | 5 | PASSED | DUPLICATE_AUTHOR |', report)
            for path in (first / 'quality-analysis.md', first / 'summary.json',
                         batch / 'analysis.json', batch / 'analysis.jsonl'):
                self.assertNotIn('模拟作者', path.read_text(encoding='utf-8'))
                self.assertNotIn('https://openalex.org/', path.read_text(encoding='utf-8'))

    def test_missing_ids_never_merge_names_and_ids_are_scoped_to_one_paper(self):
        stats = Analysis()
        author = {'author': {'display_name': '同名', 'id': 'A1'}}
        missing = {'author': {'display_name': '同名'}}
        for line, authors in enumerate(([author], [author], [missing, missing],
                                        [author, {'author': {'id': ' A1 ', 'display_name': '别名'}}]), 1):
            work = {**PAPER, 'authorships': authors}
            stats.add(line, *clean_record(work, 'openalex', 2026))
        self.assertEqual(stats.summary(4)['issue_counts'], {'AUTHOR_INCOMPLETE': 1, 'DUPLICATE_AUTHOR': 1})

    def test_bad_rows_and_empty_batch(self):
        stats = Analysis()
        self.assertEqual(stats.summary(0)['by_year'], {})
        for line, bad in enumerate((b'', b'[]', json.dumps({**PAPER, 'authorships': [None]}).encode(),
                                    json.dumps({**PAPER, 'id': None, 'authorships': 'bad'}).encode()), 1):
            parsed = process_line(bad, {'source': 'openalex', 'synthetic': True}, line, 2026)
            stats.add(line, *parsed)
        result = stats.summary(4)
        self.assertEqual(result['by_field'], {'REJECTED': 4})
        self.assertEqual(result['by_year'], {'REJECTED': 4})
        self.assertEqual(result['affected'], 4)
        with self.assertRaises(ValueError):
            stats.summary(5)

    def test_merge_counts_physical_lines_and_dblp_scope(self):
        combined = Analysis()
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'sample'
            run_batch(EXAMPLES / 'manifest.json', output, 2026)
            combined.merge(read(output / 'analysis.json'))
        dblp = Analysis()
        record = {**PAPER, 'id': 'https://dblp.org/rec/demo/paper', 'primary_topic': None}
        dblp.add(1, *clean_record(record, 'dblp', 2026))
        combined.merge(dblp.summary(1))
        result = combined.summary(4)
        self.assertEqual(result['by_year'], {'2025': 4})
        self.assertEqual(result['by_field'], {'OA:T9900000001': 2, 'UNKNOWN': 1, 'DBLP:CS': 1})
        self.assertEqual(result['issue_counts'], {'AUTHORS_MISSING': 4, 'CLASSIFICATION_REQUIRED': 1})
