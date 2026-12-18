"""5 号清洗与对账的离线回归。可用 unittest 独立运行。"""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from app.quality import clean_record, run_batch
from app.quality_reconcile import reconcile

EXAMPLES = Path(__file__).resolve().parents[2] / 'docs' / 'examples'
WORK = json.loads((EXAMPLES / 'records.jsonl').read_bytes().splitlines()[0])
MANIFEST = json.loads((EXAMPLES / 'manifest.json').read_bytes())


def clean(**fields):
    return clean_record({**WORK, **fields}, 'openalex', 2026)


def lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


class CleaningTests(unittest.TestCase):
    def test_text_and_doi_keep_evidence(self):
        work = dict(WORK, title='  <b>Ａ</b> \t  Cafe\u0301<br>检索²  ',
                    doi=' https://doi.org/10.9999/AbC ', snapshot={'part': 'demo', 'line': 202})
        before = copy.deepcopy(work)
        cleaned, row = clean_record(work, 'openalex', 2026)
        self.assertEqual(work, before)
        self.assertEqual(row['status'], 'PASSED')
        self.assertEqual(cleaned['title'], 'A Café 检索²')
        self.assertEqual(cleaned['doi'], '10.9999/abc')
        self.assertEqual(cleaned['achievement_type'], 'paper')
        self.assertEqual(cleaned['snapshot'], before['snapshot'])
        self.assertEqual(cleaned['source_url'], work['id'])
        self.assertIn('title', row['changed_fields'])
        self.assertEqual(clean(doi='DOI: 10.9999/ABC')[0]['doi'], '10.9999/abc')
        self.assertEqual(clean(title='前<script>跳过</script>后')[0]['title'], '前后')

    def test_title_boundaries(self):
        for value in (None, '', ' \t ', '<i></i>', 1):
            self.assertEqual(clean(title=value)[1]['issues'], ['TITLE_MISSING'])
        for n in (1, 2, 500, 501):
            expected = ['TITLE_INVALID'] if n in (1, 501) else []
            self.assertEqual(clean(title='文' * n)[1]['issues'], expected)

    def test_date_precision_and_bounds(self):
        for year in (1900, 2027, None, '2025'):
            self.assertEqual(clean(publication_year=year)[1]['issues'], [])
        for year in (1899, 2028, True, 2001.1, '203x', {}, []):
            self.assertEqual(clean(publication_year=year)[1]['issues'], ['DATE_INVALID'])
        for value in ('2024', '2024-02', '2024-02-29'):
            data, row = clean(publication_date=value, publication_year=None)
            self.assertEqual(row['issues'], [])
            self.assertEqual((data['publication_date'], data['publication_year']), (value, 2024))
        for value in ('2025-02-29', '2025-13', '2024-01', '20250101', [], 2025):
            self.assertEqual(clean(publication_date=value)[1]['issues'], ['DATE_INVALID'])
        self.assertIsNone(clean(publication_year=None)[0]['publication_year'])
        self.assertEqual(clean_record(dict(WORK, publication_year=2028), 'openalex', 2027)[1]['issues'], [])

    def test_classification(self):
        topic = dict(WORK['primary_topic'], domain={'id': 'https://openalex.org/domains/1',
                                                   'display_name': '学科'})
        field = clean(primary_topic=topic)[0]['classification']
        self.assertEqual(field['path'], ['OA:1', 'OA:T9900000001'])
        self.assertEqual(field['primary'], field['path'][-1])
        for value in (None, {}, 'topic', {'id': 'X'}, dict(topic, field=topic['domain'])):
            self.assertEqual(clean(primary_topic=value)[1]['issues'], ['CLASSIFICATION_REQUIRED'])
        dblp = dict(WORK, id='https://dblp.org/rec/journals/demo/2026', primary_topic=None,
                    _raw_record={'info': {'title': 'raw'}})
        record, row = clean_record(dblp, 'dblp', 2026)
        self.assertEqual(row['status'], 'PASSED')
        self.assertEqual(record['classification']['primary'], 'DBLP:CS')
        self.assertNotIn('_raw_record', record)

    def test_nested_private_fields_do_not_leak(self):
        work = dict(WORK, authorships=[{'author': {'display_name': '模拟作者', 'E-mail': '隐私样例'}}],
                    phone_number='隐私样例', more={'身份证号': '隐私样例'})
        result, row = clean_record(work, 'openalex', 2026)
        self.assertEqual(row['issues'], ['SENSITIVE_FIELD'])
        self.assertNotIn('隐私样例', str((result, row)))
        self.assertIn('模拟作者', str(result))
        self.assertIn('隐私样例', str(work))

    def test_sources_and_bad_fields(self):
        for url in ('http://example.org', 'https://', 'https://x:bad/', 'https://x y', 'https://x@host', None):
            record, row = clean(source_url=url)
            self.assertIsNone(record['source_url'])
            self.assertEqual(row['issues'], ['URL_INVALID'])
        for identity in ('https://openalex.org/W', 'https://openalex.org/Wa', [], None):
            self.assertEqual(clean(id=identity)[1]['status'], 'REJECTED')
        self.assertEqual(clean(type=[], doi={})[1]['issues'], ['ID_INVALID', 'TYPE_UNKNOWN'])

    def test_all_issues_and_severity(self):
        _, row = clean(title='', type='other', publication_year=1800, primary_topic=None)
        self.assertEqual(row['status'], 'ISOLATED')
        self.assertEqual(row['issues'], ['CLASSIFICATION_REQUIRED', 'DATE_INVALID', 'TITLE_MISSING', 'TYPE_UNKNOWN'])
        self.assertEqual(clean(title='', id=None)[1]['status'], 'REJECTED')


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.output = self.folder / 'out'

    def prepare(self, payload, **fields):
        (self.folder / 'records.jsonl').write_bytes(payload)
        manifest = self.folder / 'manifest.json'
        manifest.write_text(json.dumps({**MANIFEST, 'count': 1, **fields}), encoding='utf-8')
        return manifest

    def test_example_and_replay(self):
        manifest = EXAMPLES / 'manifest.json'
        digest = hashlib.sha256((EXAMPLES / 'records.jsonl').read_bytes()).hexdigest()
        report = run_batch(manifest, self.output, 2026)
        self.assertEqual(report['file_sha256'], digest)
        self.assertEqual(report['progress'], {'PASSED': 2, 'REVIEW_REQUIRED': 1, 'ISOLATED': 0, 'REJECTED': 0})
        self.assertEqual(report['issue_counts'], {'CLASSIFICATION_REQUIRED': 1})
        again = self.folder / 'again'
        run_batch(manifest, again, 2026)
        for path in self.output.iterdir():
            self.assertEqual(path.read_bytes(), (again / path.name).read_bytes())
        with self.assertRaises(ValueError):
            run_batch(manifest, self.output, 2026)

    def test_invalid_lines_keep_positions(self):
        raw = b'\xff\n\n{"synthetic":true}\n1\nNaN\n{"x":1e999}\n' + json.dumps(WORK).encode()
        path = self.prepare(raw, count=7, sha256=hashlib.sha256(raw).hexdigest())
        summary = run_batch(path, self.output, 2026)
        self.assertEqual(summary['progress']['REJECTED'], 6)
        self.assertEqual(summary['issue_counts']['INVALID_JSON'], 4)
        rows = lines(self.output / 'issues.jsonl')
        self.assertEqual([row['line'] for row in rows], list(range(1, 8)))
        self.assertEqual([row['line'] for row in lines(self.output / 'cleaned.jsonl')], [3, 7])
        self.assertEqual(rows[-1]['status'], 'PASSED')
        self.assertEqual((self.folder / 'records.jsonl').read_bytes(), raw)

    def test_bad_manifest_leaves_no_output(self):
        for change in ({'count': True}, {'count': 2}, {'sha256': 'bad'}, {'source': 'unknown'},
                       {'synthetic': 1}, {'license_basis': ' '}, {'file': '../records.jsonl'},
                       {'acquired_at': '2026-01-01'}, {'acquired_at': 'invalid'}, {'achievement_type': 'project'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                run_batch(self.prepare(json.dumps(WORK).encode(), **change), self.output, 2026)
            self.assertFalse(self.output.exists())

    def test_reject_mixed_batch_and_bom(self):
        for change in ({'source': 'dblp'}, {'synthetic': False}, {'id': 'https://dblp.org/rec/demo'}):
            payload = '\n'.join(map(json.dumps, [WORK, {**WORK, **change}])).encode()
            with self.assertRaises(ValueError):
                run_batch(self.prepare(payload, count=2), self.output, 2026)
            self.assertFalse(self.output.exists())
        with self.assertRaises(ValueError):
            run_batch(self.prepare(b'\xef\xbb\xbf{}'), self.output, 2026)

    def test_empty(self):
        report = run_batch(self.prepare(b'', count=0), self.output, 2026)
        self.assertEqual(sum(report['progress'].values()), 0)
        self.assertEqual(lines(self.output / 'issues.jsonl'), [])

    def test_no_partial_output_on_mismatch(self):
        path = self.prepare(json.dumps(WORK).encode())
        report = self.folder / 'receipt.json'
        report.write_text('{}', encoding='utf-8')
        with self.assertRaises(ValueError):
            run_batch(path, self.output, 2026, report)
        self.assertFalse(self.output.exists())
        with self.assertRaises(ValueError):
            run_batch(path, self.output, 0)

    def test_published_or_replayed_without_quality_issues_still_differs(self):
        changes = [{'publication_date': '2025-02-30'}, {'source_url': 'http://example.invalid'},
                   {'extra': {'email': 'synthetic@example.invalid'}}]
        payload = b'\n'.join(json.dumps({**WORK, **fields}).encode() for fields in changes)
        summary = run_batch(self.prepare(payload, count=3), self.output, 2026)
        rows = lines(self.output / 'issues.jsonl')
        for status in ('published', 'unchanged'):
            progress = dict.fromkeys(('published', 'unchanged', 'review_required', 'failed'), 0)
            progress[status] = 3
            receipt = {**summary, 'progress': progress,
                       'rows': [dict(row, status=status, issues=[]) for row in rows]}
            self.assertEqual(reconcile(summary, rows, receipt)['comparison'], {'DIFFERENT': 3})

    def test_repeat_preserves_issues_and_flags_missing_review(self):
        path = EXAMPLES / 'manifest.json'
        summary = run_batch(path, self.output, 2026)
        rows = lines(self.output / 'issues.jsonl')
        receipt = {**summary, 'progress': {'published': 0, 'unchanged': 3, 'review_required': 0, 'failed': 0},
                   'rows': [dict(row, status='unchanged') for row in rows]}
        self.assertEqual(reconcile(summary, rows, receipt)['comparison'], {'UNCHANGED': 3})
        receipt['rows'][-1]['issues'] = []
        self.assertEqual(reconcile(summary, rows, receipt)['comparison']['DIFFERENT'], 1)
        with self.assertRaises(ValueError):
            reconcile(summary, rows[:2], receipt)
        with self.assertRaises(ValueError):
            reconcile(summary, rows[:2] * 2, receipt)

    def test_reconcile_by_line_and_validate_receipt(self):
        payload = b'\n'.join(json.dumps(dict(WORK, **fields)).encode() for fields in
                             ({}, {}, {'title': ''}, {'publication_date': '2025-15'}))
        manifest = self.prepare(payload, count=4)
        summary = run_batch(manifest, self.output, 2026)
        rows = lines(self.output / 'issues.jsonl')
        states = ['published', 'unchanged', 'review_required', 'published']
        receipt = {**summary, 'progress': {'published': 2, 'unchanged': 1, 'review_required': 1, 'failed': 0},
                   'rows': [{'line': i, 'status': status, 'external_id': WORK['id'],
                             'issues': ['TITLE_INVALID'] if i == 3 else []} for i, status in enumerate(states, 1)]}
        receipt['rows'].reverse()
        path = self.folder / 'receipt.json'
        path.write_text(json.dumps(receipt), encoding='utf-16')
        out = self.folder / 'checked'
        run_batch(manifest, out, 2026, path)
        result = json.loads((out / 'reconciliation.json').read_bytes())
        self.assertEqual([row['result'] for row in result['rows']], ['MATCH', 'UNCHANGED', 'RULE_MAPPING', 'DIFFERENT'])
        for change in ({'batch_id': 'other'}, {'file_sha256': 'wrong'}, {'synthetic': 1},
                       {'rows': []}, {'progress': {}}, {'rows': receipt['rows'][:2] * 2}):
            with self.assertRaises(ValueError):
                reconcile(summary, rows, {**receipt, **change})
        for change in ({'line': 0}, {'external_id': 'other'}, {'issues': None}, {'status': 'unknown'}):
            invalid = copy.deepcopy(receipt)
            invalid['rows'][0].update(change)
            with self.assertRaises(ValueError):
                reconcile(summary, rows, invalid)
