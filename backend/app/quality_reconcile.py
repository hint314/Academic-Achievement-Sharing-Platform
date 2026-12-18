"""将 5 号质量结论和 4 号入库回执按批次原行号对齐。"""
from collections import Counter

IMPORT_STATES = ('published', 'unchanged', 'review_required', 'failed')
IMPORT_CODES = {'TITLE_MISSING': 'TITLE_INVALID', 'TYPE_UNKNOWN': 'TYPE_REVIEW_REQUIRED'}


def import_issues(issues, *, year_only):
    """保留旧回执中的标题、类型及年份问题码，完整日期错误使用 DATE_INVALID。"""
    return ['YEAR_INVALID' if year_only and code == 'DATE_INVALID' else IMPORT_CODES.get(code, code)
            for code in issues]


def index_rows(summary, report):
    if not isinstance(report, dict):
        raise ValueError('导入报告应为 JSON 对象')
    for key in ('batch_id', 'source', 'synthetic', 'file_sha256', 'total'):
        if type(report.get(key)) is not type(summary[key]) or report[key] != summary[key]:
            raise ValueError(f'导入报告与本批次不符，检查 {key}')
    rows = report.get('rows')
    if not isinstance(rows, list) or len(rows) != summary['total']:
        raise ValueError('导入报告行数不符')
    indexed = {}
    counts = dict.fromkeys(IMPORT_STATES, 0)
    for row in rows:
        line = row.get('line') if isinstance(row, dict) else None
        if type(line) is not int or not 1 <= line <= len(rows) or line in indexed:
            raise ValueError('导入报告行号缺失、重复或越界')
        codes = row.get('issues')
        if (row.get('status') not in IMPORT_STATES or not isinstance(codes, list)
                or not all(isinstance(code, str) for code in codes)):
            raise ValueError(f'导入报告第 {line} 行状态或原因码异常')
        counts[row['status']] += 1
        indexed[line] = row
    progress = report.get('progress')
    if progress != counts or any(type(count) is not int for count in progress.values()):
        raise ValueError('导入报告的汇总与明细不一致')
    return indexed


def compare(row, receipt):
    status = receipt['status']
    issues = set(row['issues'])
    reported = set(receipt['issues'])
    if set(import_issues(issues, year_only='YEAR_INVALID' in reported)) != reported:
        return 'DIFFERENT'
    if status == 'unchanged':
        # 重放只能证明库内已有这一行，不能据此认定曾发布。
        return 'UNCHANGED'
    expected = {'PASSED': 'published', 'REJECTED': 'failed', 'ISOLATED': 'review_required',
                'REVIEW_REQUIRED': 'review_required'}[row['status']]
    if status != expected:
        return 'DIFFERENT'
    if issues != reported or row['status'] == 'ISOLATED':
        return 'RULE_MAPPING'
    return 'MATCH'


def reconcile(summary, rows, report):
    indexed = index_rows(summary, report)
    counts = Counter()
    results = []
    for row in rows:
        line = row['line']
        receipt = indexed.pop(line, None)
        if receipt is None:
            raise ValueError('质量报告行号重复或越界')
        if row['external_id'] is not None and receipt.get('external_id') != row['external_id']:
            raise ValueError(f'导入报告第 {line} 行来源 ID 不符')
        outcome = compare(row, receipt)
        counts[outcome] += 1
        results.append({'line': line, 'quality_status': row['status'], 'quality_issues': row['issues'],
                        'import_status': receipt['status'], 'import_issues': receipt['issues'],
                        'result': outcome})
    if indexed:
        raise ValueError('质量报告缺行')
    return {**summary, 'import_progress': report['progress'], 'import_run_id': report.get('run_id'),
            'comparison': dict(counts), 'rows': results}
