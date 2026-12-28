"""论文对的离线重复候选分析。只输出提示，不修改数据或发布状态。"""
import argparse
import hashlib
import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import TemporaryDirectory

from .quality import normalize_title

VERSION = 'p05-disambiguation-v1'
TITLE_RULE = 'p05-title-candidate-v1'
NEAR_TITLE_THRESHOLD = 0.88
YEAR_TOLERANCE = 1

CODE_TEXT = {
    'TITLE_EXACT_NORMALIZED': '题名归一化后一致',
    'TITLE_NEAR': '题名归一化后高度相近',
    'DOI_MATCH': '规范化 DOI 一致',
    'YEAR_MATCH': '出版年份一致',
    'YEAR_ADJACENT': '出版年份相差一年，可能是不同发布阶段',
    'AUTHOR_ID_MATCH': '存在相同的来源作者标识',
    'AUTHOR_NAME_MATCH': '作者姓名命中，仅作为候选提示',
    'INSTITUTION_MATCH': '作者机构命中',
    'DOI_MISSING_BOTH': '两条记录都缺少 DOI',
    'DOI_MISSING_ONE': '其中一条记录缺少 DOI',
    'YEAR_MISSING_BOTH': '两条记录都缺少年份',
    'YEAR_MISSING_ONE': '其中一条记录缺少年份',
    'AUTHOR_INFORMATION_MISSING_BOTH': '两条记录都缺少可比对的作者信息',
    'AUTHOR_INFORMATION_MISSING_ONE': '其中一条记录缺少可比对的作者信息',
    'AUTHOR_NAME_ONLY': '作者只有姓名证据，没有相同来源 ID',
    'DOI_CONFLICT': '两条记录都有 DOI 但数值不同，阻止自动候选',
    'DOI_TITLE_CONFLICT': 'DOI 相同但题名不足以对应，需排查标识错误',
    'TITLE_MISSING': '至少一条记录缺少可比对的题名',
    'TITLE_DISSIMILAR': '归一化题名相似度不足',
    'YEAR_GAP': '两条记录都有年份但跨度超过一年',
    'AUTHOR_CONFLICT': '两边都有作者信息但没有姓名或来源 ID 交集',
    'INSTITUTION_CONFLICT': '同名作者在不同机构，缺少相同来源 ID',
    'INSUFFICIENT_EVIDENCE': '只有题名信号，缺少 DOI、作者或其他独立佐证',
    'AUTHOR_DIFFERS_WITH_DOI': 'DOI 一致但作者信息不同，需人工核对',
    'YEAR_DIFFERS_WITH_DOI': 'DOI 一致但年份跨度较大，需人工核对',
    'INSTITUTION_DIFFERS_WITH_DOI': 'DOI 一致但同名作者机构不同，需人工核对',
}


class PairInputError(ValueError):
    """候选分析输入不满足离线标注对约定。"""


def ordered_unique(values):
    return list(dict.fromkeys(values))


def fold_text(value):
    """用于比较，不替换输入记录中的原值。"""
    if not isinstance(value, str):
        return ''
    decomposed = unicodedata.normalize('NFKD', value)
    return ''.join(char for char in decomposed if not unicodedata.combining(char)).casefold()


def title_key(value):
    text = fold_text(normalize_title(value)).replace('&', ' and ')
    chars = [char if char.isalnum() else ' ' for char in text]
    return ' '.join(''.join(chars).split())


def compact_key(value):
    return ''.join(char for char in fold_text(normalize_title(value)) if char.isalnum())


def doi_key(value):
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    text = re.sub(r'^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)', '', text)
    return text or None


def record_year(record):
    value = record.get('publication_year', record.get('year'))
    return value if type(value) is int else None


def extract_authors(record):
    """兼容 OpenAlex authorships 和简化 authors 输入。"""
    source = record.get('authorships')
    if source is None:
        source = record.get('authors') or []
    if not isinstance(source, list):
        return []
    authors = []
    for entry in source:
        if isinstance(entry, str):
            name, identity, institutions = entry, None, []
        elif isinstance(entry, dict):
            nested = entry.get('author') if isinstance(entry.get('author'), dict) else {}
            name = nested.get('display_name') or entry.get('display_name') or entry.get('name')
            identity = nested.get('id') or entry.get('id')
            raw_institutions = entry.get('institutions') or entry.get('affiliations') or []
            institutions = []
            if isinstance(raw_institutions, list):
                for institution in raw_institutions:
                    if isinstance(institution, str):
                        institutions.append(institution)
                    elif isinstance(institution, dict):
                        label = institution.get('display_name') or institution.get('name')
                        if isinstance(label, str):
                            institutions.append(label)
        else:
            continue
        authors.append({
            'name': name.strip() if isinstance(name, str) and name.strip() else None,
            'id': identity.strip() if isinstance(identity, str) and identity.strip() else None,
            'institutions': [item.strip() for item in institutions if isinstance(item, str) and item.strip()],
        })
    return authors


def record_view(record):
    """只输出判重需要的原值，不复制任意附加字段。"""
    return {
        'record_id': str(record.get('record_id', record.get('id', ''))),
        'title': record.get('title'),
        'year': record_year(record),
        'doi': record.get('doi'),
        'authors': extract_authors(record),
    }


def record_features(record):
    authors = extract_authors(record)
    names = {compact_key(item['name']) for item in authors if item['name']}
    ids = {item['id'] for item in authors if item['id']}
    institutions = {
        compact_key(label) for item in authors for label in item['institutions'] if label
    }
    return {
        'title': title_key(record.get('title')),
        'year': record_year(record),
        'doi': doi_key(record.get('doi')),
        'names': {value for value in names if value},
        'ids': ids,
        'institutions': {value for value in institutions if value},
    }


def similarity(left, right):
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    return round(SequenceMatcher(None, left, right, autojunk=False).ratio(), 4)


def analyze_pair(pair):
    left, right = record_features(pair['left']), record_features(pair['right'])
    reasons, warnings, blockers = [], [], []
    score = similarity(left['title'], right['title'])
    title_signal = False
    if not left['title'] or not right['title']:
        blockers.append('TITLE_MISSING')
    elif left['title'] == right['title']:
        title_signal = True
        reasons.append('TITLE_EXACT_NORMALIZED')
    elif score >= NEAR_TITLE_THRESHOLD:
        title_signal = True
        reasons.append('TITLE_NEAR')
    else:
        blockers.append('TITLE_DISSIMILAR')

    doi_match = bool(left['doi'] and left['doi'] == right['doi'])
    doi_conflict = bool(left['doi'] and right['doi'] and left['doi'] != right['doi'])
    if doi_match:
        reasons.append('DOI_MATCH')
    elif doi_conflict:
        blockers.append('DOI_CONFLICT')
    elif left['doi'] and right['doi']:
        raise AssertionError('DOI 比较分支遗漏')
    elif left['doi'] or right['doi']:
        warnings.append('DOI_MISSING_ONE')
    else:
        warnings.append('DOI_MISSING_BOTH')

    year_diff = None
    year_compatible = True
    if left['year'] is not None and right['year'] is not None:
        year_diff = abs(left['year'] - right['year'])
        if year_diff == 0:
            reasons.append('YEAR_MATCH')
        elif year_diff <= YEAR_TOLERANCE:
            reasons.append('YEAR_ADJACENT')
        else:
            year_compatible = False
    elif left['year'] is None and right['year'] is None:
        warnings.append('YEAR_MISSING_BOTH')
    else:
        warnings.append('YEAR_MISSING_ONE')

    shared_names = left['names'] & right['names']
    shared_ids = left['ids'] & right['ids']
    shared_institutions = left['institutions'] & right['institutions']
    has_left_authors, has_right_authors = bool(left['names'] or left['ids']), bool(right['names'] or right['ids'])
    author_match = bool(shared_names or shared_ids)
    if shared_ids:
        reasons.append('AUTHOR_ID_MATCH')
    if shared_names:
        reasons.append('AUTHOR_NAME_MATCH')
        if not shared_ids:
            warnings.append('AUTHOR_NAME_ONLY')
    if shared_institutions:
        reasons.append('INSTITUTION_MATCH')
    if not has_left_authors and not has_right_authors:
        warnings.append('AUTHOR_INFORMATION_MISSING_BOTH')
    elif not has_left_authors or not has_right_authors:
        warnings.append('AUTHOR_INFORMATION_MISSING_ONE')

    author_conflict = has_left_authors and has_right_authors and not author_match
    institution_conflict = bool(
        shared_names and not shared_ids and left['institutions'] and right['institutions']
        and not shared_institutions
    )
    if doi_match and not title_signal:
        blockers.append('DOI_TITLE_CONFLICT')

    # DOI 精确一致是强证据；作者或年份差异保留为人工核对警告。
    if doi_match:
        if author_conflict:
            warnings.append('AUTHOR_DIFFERS_WITH_DOI')
        if not year_compatible:
            warnings.append('YEAR_DIFFERS_WITH_DOI')
        if institution_conflict:
            warnings.append('INSTITUTION_DIFFERS_WITH_DOI')
    else:
        if author_conflict:
            blockers.append('AUTHOR_CONFLICT')
        if institution_conflict:
            blockers.append('INSTITUTION_CONFLICT')
        if not year_compatible:
            blockers.append('YEAR_GAP')

    independent_support = doi_match and title_signal or bool(title_signal and author_match)
    if not independent_support and not blockers:
        blockers.append('INSUFFICIENT_EVIDENCE')
    reasons, warnings, blockers = map(ordered_unique, (reasons, warnings, blockers))
    candidate = not blockers
    if candidate:
        confidence = 'high' if doi_match or (
            'AUTHOR_ID_MATCH' in reasons and 'YEAR_MATCH' in reasons
        ) else 'medium'
    else:
        confidence = 'not_candidate'
    codes = ordered_unique(reasons + warnings + blockers)
    return {
        'pair_id': pair['pair_id'], 'candidate': candidate, 'confidence': confidence,
        'reasons': reasons, 'warnings': warnings, 'blockers': blockers,
        'explanations': [CODE_TEXT[code] for code in codes],
        'features': {
            'title_similarity': score, 'normalized_titles': [left['title'], right['title']],
            'normalized_dois': [left['doi'], right['doi']], 'year_difference': year_diff,
            'shared_author_names': sorted(shared_names), 'shared_author_ids': sorted(shared_ids),
            'shared_institutions': sorted(shared_institutions),
        },
        'left': record_view(pair['left']), 'right': record_view(pair['right']),
    }


def validate_pair(value, number):
    if not isinstance(value, dict):
        raise PairInputError(f'第 {number} 行应为 JSON 对象')
    pair_id = value.get('pair_id')
    if not isinstance(pair_id, str) or not pair_id.strip():
        raise PairInputError(f'第 {number} 行缺少 pair_id')
    if 'expected_duplicate' in value and type(value['expected_duplicate']) is not bool:
        raise PairInputError(f'第 {number} 行 expected_duplicate 应为布尔值')
    for side in ('left', 'right'):
        record = value.get(side)
        if not isinstance(record, dict):
            raise PairInputError(f'第 {number} 行 {side} 应为记录对象')
        identity = record.get('record_id', record.get('id'))
        if isinstance(identity, bool) or not isinstance(identity, (str, int)):
            raise PairInputError(f'第 {number} 行 {side} 缺少记录标识')
    return value


def read_pairs(path):
    raw = Path(path).read_bytes()
    if raw.startswith(b'\xef\xbb\xbf'):
        raise PairInputError('输入请使用无 BOM 的 UTF-8 JSONL')
    pairs = []
    seen = set()
    for number, line in enumerate(raw.splitlines(), 1):
        try:
            value = json.loads(line.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            raise PairInputError(f'第 {number} 行不是有效的 UTF-8 JSON') from None
        pair = validate_pair(value, number)
        pair_id = pair['pair_id'].strip()
        if pair_id in seen:
            raise PairInputError(f'第 {number} 行 pair_id 重复：{pair_id}')
        seen.add(pair_id)
        pairs.append(pair)
    if not pairs:
        raise PairInputError('输入文件没有标注对')
    return raw, pairs


def evaluate(results, pairs):
    labeled = [pair for pair in pairs if 'expected_duplicate' in pair]
    positives = sum(pair['expected_duplicate'] for pair in labeled)
    by_id = {pair['pair_id']: pair for pair in pairs}
    labeled_results = [
        result for result in results if 'expected_duplicate' in by_id[result['pair_id']]
    ]
    predicted = sum(result['candidate'] for result in labeled_results)
    tp = sum(result['candidate'] and by_id[result['pair_id']]['expected_duplicate']
             for result in labeled_results)
    fp_ids = [result['pair_id'] for result in labeled_results
              if result['candidate'] and not by_id[result['pair_id']]['expected_duplicate']]
    fn_ids = [result['pair_id'] for result in labeled_results
              if not result['candidate'] and by_id[result['pair_id']]['expected_duplicate']]
    tn = sum(pair['expected_duplicate'] is False for pair in labeled) - len(fp_ids)
    precision = round(tp / predicted, 4) if predicted else 0.0
    recall = round(tp / positives, 4) if positives else 0.0
    return {
        'labeled_pairs': len(labeled), 'positive_pairs': positives,
        'negative_pairs': len(labeled) - positives, 'predicted_candidates': predicted,
        'true_positive': tp, 'false_positive': len(fp_ids), 'false_negative': len(fn_ids),
        'true_negative': tn, 'precision': precision, 'recall': recall,
        'false_positive_ids': fp_ids, 'false_negative_ids': fn_ids,
    }


def dump_jsonl(path, rows):
    path.write_text(''.join(json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False) + '\n'
                            for row in rows), encoding='utf-8', newline='\n')


def markdown_report(summary, results):
    lines = [
        '# 5 号 · 疑似重复离线候选报告', '',
        f'- 规则版本：`{VERSION}`', f'- 题名归一化：`{TITLE_RULE}`',
        f'- 输入摘要：`{summary["input_sha256"]}`',
        f'- 标注对：{summary["total_pairs"]}；候选：{summary["candidate_count"]}', '',
        '## 评估', '',
        f'- 正例 {summary["evaluation"]["positive_pairs"]}，负例 {summary["evaluation"]["negative_pairs"]}',
        f'- 正确命中 {summary["evaluation"]["true_positive"]}，误报 {summary["evaluation"]["false_positive"]}，'
        f'漏报 {summary["evaluation"]["false_negative"]}，真负 {summary["evaluation"]["true_negative"]}',
        f'- 精确率 {summary["evaluation"]["precision"]:.4f}，召回率 {summary["evaluation"]["recall"]:.4f}', '',
        '| pair_id | 结论 | 置信度 | 原因 | 限制或冲突 |', '| --- | --- | --- | --- | --- |',
    ]
    for result in results:
        lines.append(
            f'| {result["pair_id"]} | {"候选" if result["candidate"] else "非候选"} '
            f'| {result["confidence"]} | {"、".join(result["reasons"]) or "无"} '
            f'| {"、".join(result["warnings"] + result["blockers"]) or "无"} |'
        )
    lines += ['', '## 误报与漏报', '',
              f'- 误报：{"、".join(summary["evaluation"]["false_positive_ids"]) or "无"}',
              f'- 漏报：{"、".join(summary["evaluation"]["false_negative_ids"]) or "无"}', '',
              '## 使用边界', '',
              '本报告只生成人工核查候选，不自动合并、不改变清洗状态、不写数据库。标识冲突和信息缺失必须保留在候选旁供人工解释。', '']
    return '\n'.join(lines)


def analyze_file(input_path, output_path):
    input_path, output_path = Path(input_path), Path(output_path)
    raw, pairs = read_pairs(input_path)
    if output_path.exists():
        raise PairInputError('输出目录已存在，请指定新目录，避免覆盖旧报告')
    results = [analyze_pair(pair) for pair in pairs]
    candidates = [result for result in results if result['candidate']]
    evaluation = evaluate(results, pairs)
    summary = {
        'analysis_version': VERSION, 'title_rule': TITLE_RULE,
        'input_file': input_path.name, 'input_sha256': hashlib.sha256(raw).hexdigest(),
        'total_pairs': len(results), 'candidate_count': len(candidates),
        'blocked_count': len(results) - len(candidates), 'evaluation': evaluation,
        'reason_counts': {code: sum(code in result['reasons'] for result in results)
                          for code in sorted(CODE_TEXT)},
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_path.parent) as temp:
        folder = Path(temp) / 'result'
        folder.mkdir()
        dump_jsonl(folder / 'candidates.jsonl', candidates)
        dump_jsonl(folder / 'all_pairs.jsonl', results)
        (folder / 'summary.json').write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
            encoding='utf-8', newline='\n',
        )
        (folder / 'report.md').write_text(markdown_report(summary, results), encoding='utf-8', newline='\n')
        folder.rename(output_path)
    return summary


def main():
    parser = argparse.ArgumentParser(description='离线生成论文重复候选，不执行自动合并')
    parser.add_argument('pairs', type=Path, help='UTF-8 JSONL 标注对文件')
    parser.add_argument('--output', required=True, type=Path, help='尚不存在的新输出目录')
    args = parser.parse_args()
    try:
        summary = analyze_file(args.pairs, args.output)
    except (OSError, PairInputError) as exc:
        parser.exit(2, f'候选分析未完成：{exc}\n')
    print(json.dumps({
        'total_pairs': summary['total_pairs'], 'candidate_count': summary['candidate_count'],
        'evaluation': summary['evaluation'],
    }, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
