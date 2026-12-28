"""本地复算人工标注。仅接受本次冻结结果的完整二值判断。"""
import hashlib
import json
from pathlib import Path
import sys


def score(data, results):
    version = hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()
    if not isinstance(data, dict) or data.get('version') != version:
        raise ValueError('结果版本不一致')
    answers = data.get('answers')
    keys = {term+'-'+wid for term, ids in results.items() for wid in ids}
    if len(results) != 20 or any(len(ids) > 10 or len(ids) != len(set(ids)) for ids in results.values()):
        raise ValueError('基准结果不符合 20 条查询、每条最多 10 项的要求')
    if not isinstance(answers, dict) or set(answers) != keys:
        raise ValueError('标注不完整或存在未知条目')
    if any(type(v) is not int or v not in (0, 1) for v in answers.values()):
        raise ValueError('判断必须为整数 0 或 1')
    return {term: sum(answers[term+'-'+wid] for wid in ids) for term, ids in results.items()}


if __name__ == '__main__':
    if len(sys.argv) not in (2, 3) or len(sys.argv) == 3 and sys.argv[2] != '--relevance':
        raise SystemExit('用法：python scripts/p03_score.py 标注文件 [--relevance]')
    filename = 'p03_ranked.json' if len(sys.argv) == 3 else 'p03_results.json'
    path = Path(__file__).resolve().parents[1] / 'backend/tests' / filename
    result = score(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig')),
                   json.loads(path.read_text(encoding='utf8')))
    for term, n in result.items():
        print(f'{term}: {n}/10')
    total = sum(result.values())
    print(f'Precision@10 = {total}/200 = {total/200:.3f}')
    sys.exit(0 if total >= 160 else 1)
