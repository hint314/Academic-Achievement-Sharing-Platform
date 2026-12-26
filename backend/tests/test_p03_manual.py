"""3 号人工修正练习，仅调用纯函数，不连接数据库。"""
import unittest
from types import SimpleNamespace

from pydantic import ValidationError

from app.identity_review import score_identity
from app.matching import norm
from app.registry import Entry
from app.statistics import _usable_snapshot


def paper(number):
    return Entry(kind='paper', external_id='test1', title='样本论文', year=2025,
                 url='https://example.org/1', number=number, venue='测试期刊')


def identity(partner):
    return dict(orcid='0000-0002-1825-0097', institution=1, names={'张三'},
                fields={1}, coauthors={norm(partner)}, domain=None)


def snapshot(revision):
    payload = dict(total=1, by_type={'paper': 1}, by_year=[],
                   by_field=[dict(key='1', label='工程', count=1)],
                   definition='测试', generated_at='2026-12-26T00:00:00Z')
    return SimpleNamespace(basis_revisions={'public': revision}, sample_size=1, result_payload=payload)


class ManualReview(unittest.TestCase):
    def test_1_non_ascii_doi(self):
        with self.assertRaises(ValidationError):
            paper('10.１２３４/demo')

    def test_1_valid_doi(self):
        self.assertEqual(paper('https://doi.org/10.1234/ABC').key(), '10.1234/abc')

    def test_2_missing_partner(self):
        score, features, _ = score_identity(identity('...'), identity('---'))
        self.assertEqual((score, features['coauthors']), (.8, 0))

    def test_2_real_partner(self):
        score, features, _ = score_identity(identity('李四'), identity('李四'))
        self.assertEqual((score, features['coauthors']), (.9, 1))

    def test_3_wrong_public_count(self):
        revision = {'size': 2, 'fingerprint': 'abc'}
        self.assertFalse(_usable_snapshot(snapshot(revision), revision))

    def test_3_valid_versions(self):
        for revision in ({'size': 1, 'fingerprint': 'abc'}, [123, 42]):
            self.assertTrue(_usable_snapshot(snapshot(revision), revision))
