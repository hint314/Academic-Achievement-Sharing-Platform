"""生成供 4、5 号共同验收的模拟论文批次，不连接数据库。"""
import argparse
import hashlib
import json
from pathlib import Path


def make_sample(directory):
    def paper(number, **changes):
        return {'id': f'https://openalex.org/W995000000000{number:03d}', 'type': 'article',
                'title': f'模拟论文 {number}', 'synthetic': True, 'publication_year': 2024,
                'primary_topic': {'id': 'https://openalex.org/T9950000001', 'display_name': '模拟领域'},
                'authorships': [], **changes}

    first = paper(1, title='  <b>ＦＡＳＴ</b>   检索  ', doi='https://doi.org/10.9999/P05-TEST')
    rows = [
        first, first,
        paper(3, primary_topic=None),
        paper(4, title='   '),
        paper(5, publication_year=1899),
        paper(6, type='unknown'),
        paper(7, title='', primary_topic=None, publication_year=1899),
        paper(8, publication_date='2024-02-30'),
        paper(9, source_url='http://example.invalid/test'),
        paper(10, extra={'email': 'synthetic@example.invalid'}),
        paper(11, id=None),
        b'{"broken":', b'[]', b'', b'\xff',
        paper(16, publication_year=None),
        paper(17, publication_date='2024-02-29'),
    ]
    write_sample(directory, rows, 'p05-synthetic-001')


def make_stage2_sample(directory):
    """从仓库样例的首行复制基础字段，固定异常位置供二阶段验收。"""
    source = Path(__file__).resolve().parents[1] / 'docs/examples/records.jsonl'
    base = json.loads(source.read_bytes().splitlines()[0])
    author = {'author': {'id': 'https://openalex.org/A501', 'display_name': '模拟作者'}}
    namesake = {'author': {'id': 'https://openalex.org/A502', 'display_name': '模拟作者'}}
    topic = base['primary_topic']

    def paper(n, **changes):
        return {**base, 'id': f'https://openalex.org/W995200000000{n:03d}',
                'authorships': [author], **changes}

    rows = [
        paper(1, authorships=[author, namesake]),
        paper(2, title=None),
        paper(3, publication_year=None, authorships=[]),
        paper(4, publication_date='2025-02-29'),
        paper(5, authorships=[author, author, author]),
        paper(6, primary_topic=None),
        paper(7, primary_topic={**topic, 'field': topic}),
        paper(8, title=' ', publication_year=1899, authorships=[author, author]),
        b'{"broken":',
        paper(10, publication_year=None, publication_date='2024-02-29',
              primary_topic={**topic, 'id': 'https://openalex.org/T9950000002'}),
    ]
    write_sample(directory, rows, 'p05-stage2-001')


def write_sample(directory, rows, batch_id):
    payload = b''.join((row if isinstance(row, bytes) else json.dumps(
        row, ensure_ascii=False, sort_keys=True).encode()) + b'\n' for row in rows)
    manifest = {'batch_id': batch_id, 'source': 'openalex', 'achievement_type': 'paper',
                'acquired_at': '2026-12-16T08:00:00+08:00', 'count': len(rows), 'synthetic': True,
                'license_basis': '自造验收数据，仅供隔离测试', 'file': 'records.jsonl',
                'sha256': hashlib.sha256(payload).hexdigest()}
    directory.mkdir(parents=True, exist_ok=False)
    (directory / manifest['file']).write_bytes(payload)
    (directory / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--stage2', action='store_true', help='生成二阶段固定质量分析样本')
    args = parser.parse_args()
    (make_stage2_sample if args.stage2 else make_sample)(args.directory)
