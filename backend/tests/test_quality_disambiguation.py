"""五号离线重复候选的正反例、解释、确定性与输出边界。"""
import json
import tempfile
import unittest
from pathlib import Path

from app.quality_disambiguation import (
    PairInputError, analyze_file, analyze_pair, compact_key, doi_key, title_key,
)

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / 'docs/examples/p05-disambiguation-pairs.jsonl'


def read_pairs(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


class DisambiguationTests(unittest.TestCase):
    def test_normalization_keeps_display_values_out_of_comparison_only(self):
        self.assertEqual(title_key('<b>Café & Data</b>.'), title_key('CAFE and DATA'))
        self.assertEqual(title_key('知识图谱：方法与应用'), title_key('知识图谱—方法与应用'))
        self.assertEqual(title_key('Multi-modal  Learning'), title_key('Multi modal learning'))
        self.assertEqual(compact_key('José Núñez'), compact_key('Jose Nunez'))
        self.assertEqual(doi_key('https://doi.org/10.5555/ABC.1'), '10.5555/abc.1')
        self.assertEqual(doi_key('doi: 10.5555/abc.1'), '10.5555/abc.1')

    def test_twenty_annotated_pairs_have_ten_positive_and_ten_negative(self):
        pairs = read_pairs(SAMPLE)
        self.assertEqual(len(pairs), 20)
        self.assertEqual(sum(pair['expected_duplicate'] for pair in pairs), 10)
        self.assertEqual(sum(not pair['expected_duplicate'] for pair in pairs), 10)
        self.assertEqual(len({pair['pair_id'] for pair in pairs}), 20)
        self.assertTrue(all(pair['note'] for pair in pairs))

    def test_annotated_pairs_hit_all_cases_without_automatic_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'result'
            summary = analyze_file(SAMPLE, output)
            evaluation = summary['evaluation']
            self.assertEqual(summary['candidate_count'], 10)
            self.assertEqual(evaluation, {
                'labeled_pairs': 20, 'positive_pairs': 10, 'negative_pairs': 10,
                'predicted_candidates': 10, 'true_positive': 10, 'false_positive': 0,
                'false_negative': 0, 'true_negative': 10, 'precision': 1.0, 'recall': 1.0,
                'false_positive_ids': [], 'false_negative_ids': [],
            })
            candidates = [json.loads(line) for line in (output / 'candidates.jsonl').read_bytes().splitlines()]
            results = {row['pair_id']: row for row in
                       (json.loads(line) for line in (output / 'all_pairs.jsonl').read_bytes().splitlines())}
            self.assertEqual({row['pair_id'] for row in candidates}, {f'P{i:02}' for i in range(1, 11)})
            self.assertTrue(all(row['candidate'] for row in candidates))
            self.assertIn('AUTHOR_INFORMATION_MISSING_BOTH', results['P05']['warnings'])
            self.assertIn('AUTHOR_NAME_ONLY', results['P02']['warnings'])
            self.assertIn('DOI_CONFLICT', results['N03']['blockers'])
            self.assertIn('DOI_TITLE_CONFLICT', results['N04']['blockers'])
            self.assertIn('INSTITUTION_CONFLICT', results['N10']['blockers'])
            self.assertIn('INSUFFICIENT_EVIDENCE', results['N07']['blockers'])
            self.assertIn('作者姓名命中，仅作为候选提示', results['P09']['explanations'])
            self.assertEqual(results['P01']['left']['title'], 'Graph Learning: A Survey.')
            self.assertEqual(results['P01']['right']['doi'], 'doi:10.5555/graph.001')
            self.assertEqual(results['P02']['features']['normalized_titles'], [
                title_key('<b>知识图谱：方法与应用</b>'), title_key('知识图谱—方法与应用'),
            ])
            report = (output / 'report.md').read_text(encoding='utf-8')
            self.assertIn('正确命中 10，误报 0，漏报 0，真负 10', report)
            self.assertIn('误报：无', report)
            self.assertIn('漏报：无', report)

    def test_exact_doi_is_a_hint_even_when_other_metadata_conflicts(self):
        result = analyze_pair({
            'pair_id': 'DOI',
            'left': {'id': 'a', 'title': 'Shared Work', 'year': 2020, 'doi': '10.1/x',
                     'authors': [{'name': 'Alice', 'institutions': ['A']}]},
            'right': {'id': 'b', 'title': 'Shared Work!', 'year': 2028, 'doi': 'https://doi.org/10.1/X',
                      'authors': [{'name': 'Bob', 'institutions': ['B']}]},
        })
        self.assertTrue(result['candidate'])
        self.assertEqual(result['confidence'], 'high')
        self.assertIn('AUTHOR_DIFFERS_WITH_DOI', result['warnings'])
        self.assertIn('YEAR_DIFFERS_WITH_DOI', result['warnings'])

    def test_different_dois_block_even_when_title_and_authors_match(self):
        result = analyze_pair({
            'pair_id': 'CONFLICT',
            'left': {'id': 'a', 'title': 'Same', 'year': 2024, 'doi': '10.1/a',
                     'authors': [{'name': 'A', 'institutions': ['I']}]},
            'right': {'id': 'b', 'title': 'Same', 'year': 2024, 'doi': '10.1/b',
                      'authors': [{'name': 'A', 'institutions': ['I']}]},
        })
        self.assertFalse(result['candidate'])
        self.assertIn('DOI_CONFLICT', result['blockers'])

    def test_repeat_run_is_byte_identical_and_never_changes_input(self):
        original = SAMPLE.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            first, repeat = Path(tmp) / 'first', Path(tmp) / 'repeat'
            analyze_file(SAMPLE, first)
            analyze_file(SAMPLE, repeat)
            self.assertEqual(original, SAMPLE.read_bytes())
            self.assertEqual({path.relative_to(first) for path in first.rglob('*')},
                             {path.relative_to(repeat) for path in repeat.rglob('*')})
            for path in first.rglob('*'):
                if path.is_file():
                    self.assertEqual(path.read_bytes(), (repeat / path.relative_to(first)).read_bytes())
            with self.assertRaises(PairInputError):
                analyze_file(SAMPLE, first)

    def test_invalid_input_fails_before_creating_output(self):
        base = read_pairs(SAMPLE)[0]
        cases = [
            (bytes([255]), 'UTF-8 JSON'),
            (b'{', 'UTF-8 JSON'),
            (json.dumps({**base, 'expected_duplicate': 1}).encode(), '布尔值'),
            (b'\xef\xbb\xbf' + json.dumps(base).encode(), 'BOM'),
            (json.dumps({**base, 'expected_duplicate': 'yes'}).encode(), '布尔值'),
            (json.dumps({**base, 'pair_id': 'P01'}).encode() + b'\n' +
             json.dumps({**base, 'pair_id': 'P01'}).encode(), '重复'),
            (json.dumps({**base, 'right': {'title': 'missing id'}}).encode(), '记录标识'),
        ]
        for content, message in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as tmp:
                source, output = Path(tmp) / 'input.jsonl', Path(tmp) / 'result'
                source.write_bytes(content)
                with self.assertRaisesRegex(PairInputError, message):
                    analyze_file(source, output)
                self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
