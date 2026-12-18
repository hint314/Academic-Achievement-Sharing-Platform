"""5 号命令行演示。默认模式无需 MySQL、网络或第三方依赖。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

DEMO = Path(__file__).resolve().parents[2] / 'scripts' / 'p05_demo.py'


def run_cli(output, *options):
    return subprocess.run([sys.executable, '-X', 'utf8', '-S', DEMO, '--output', output, *options],
                          capture_output=True, encoding='utf-8')


class DemoTests(unittest.TestCase):
    def test_sample_summary_and_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / '结果目录'
            result = run_cli(output)
            self.assertEqual(result.returncode, 0, result.stderr)
            summary = (output / 'summary.json').read_text(encoding='utf-8')
            report = json.loads(summary)
            self.assertTrue(report['synthetic'])
            self.assertEqual(report['total'], 17)
            self.assertEqual(report['progress'], {'PASSED': 4, 'REVIEW_REQUIRED': 3, 'ISOLATED': 5, 'REJECTED': 5})
            self.assertEqual(report['comparison'], {})
            self.assertEqual(report['changed']['title'], 4)
            batch = report['batches'][0]
            self.assertEqual(batch['title_lines'], [1, 2, 4, 7])
            self.assertEqual(len(batch['findings']), 13)
            self.assertTrue((output / batch['folder'] / 'cleaned.jsonl').is_file())
            self.assertIn('SENSITIVE_FIELD', result.stdout)
            for value in ('synthetic@example.invalid', 'https://openalex.org/', '模拟论文'):
                self.assertNotIn(value, result.stdout + summary)
            self.assertEqual(run_cli(output).returncode, 2)
            self.assertEqual((output / 'summary.json').read_text(encoding='utf-8'), summary)

    def test_receipts_without_source_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'demo'
            result = run_cli(output, '--receipts', tmp)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(output.exists())
