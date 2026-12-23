"""离线演示 5 号清洗，按需读取已保存的 4 号导入回执。"""
import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from p05_sample import make_sample, make_stage2_sample

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from app.quality import RULE_VERSION, run_batch
from app.quality_analysis import Analysis


def read(path):
    return json.loads(path.read_bytes())


def run_demo(output, source=None, receipts=None, year=2026, *, stage2=False):
    if output.exists():
        raise ValueError('请使用新的输出目录')
    if source is None and receipts is not None:
        raise ValueError('回执目录必须配合真实批次目录使用')
    if stage2 and source is not None:
        raise ValueError('二阶段模拟样本不能和真实批次混用')
    if source is not None:
        # 复用 3 号交付校验，默认模拟演示仍然只依赖标准库。
        from verify_papers import verify
        verify(source)
        names = read(source / 'index.json')['batches']
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        work = Path(temp) / 'demo'
        work.mkdir()
        if source is None:
            sample = work / 'sample'
            (make_stage2_sample if stage2 else make_sample)(sample)
            inputs = [(sample / 'manifest.json', None)]
        else:
            inputs = [(source / name / 'manifest.json', receipts / name / 'import.json' if receipts else None)
                      for name in names]

        progress, issues, comparisons = Counter(), Counter(), Counter()
        analysis = Analysis()
        changed = Counter()
        batches = []
        for number, (manifest, receipt) in enumerate(inputs, 1):
            folder = work / f'batch-{number:03d}'
            summary = run_batch(manifest, folder, year, receipt)
            analysis.merge(read(folder / 'analysis.json'))
            progress.update(summary['progress'])
            issues.update(summary['issue_counts'])
            comparison = read(folder / 'reconciliation.json') if receipt else None
            if comparison:
                comparisons.update(comparison['comparison'])
            details = []
            alerts = []
            title_lines = []
            with ((folder / 'issues.jsonl').open(encoding='utf-8') as lines,
                  (folder / 'analysis.jsonl').open(encoding='utf-8') as analyzed):
                pairs = zip(map(json.loads, lines), map(json.loads, analyzed), strict=True)
                for row, annotation in pairs:
                    extra = sorted(set(annotation['issues']) - set(row['issues']))
                    if extra:
                        alerts.append({'line': row['line'], 'status': row['status'], 'issues': extra})
                    changed.update(row['changed_fields'])
                    if 'title' in row['changed_fields']:
                        title_lines.append(row['line'])
                    item = {key: row[key] for key in ('line', 'status', 'issues')}
                    if comparison:
                        match = comparison['rows'][row['line'] - 1]
                        item.update(result=match['result'], imported=match['import_status'])
                    if row['issues'] or item.get('result') in ('RULE_MAPPING', 'DIFFERENT'):
                        details.append(item)
            batches.append({'id': summary['batch_id'], 'folder': folder.name, 'total': summary['total'],
                            'progress': summary['progress'], 'sha256': summary['file_sha256'],
                            'title_lines': title_lines, 'alerts': alerts,
                            'comparison': comparison['comparison'] if comparison else {}, 'findings': details})

        total = sum(progress.values())
        report = dict(synthetic=source is None, rule=RULE_VERSION, year=year, total=total,
                      analysis=analysis.summary(total),
                      progress=progress, issues=issues, changed=changed, comparison=comparisons, batches=batches)
        (work / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        write_markdown(work, report)
        work.rename(output)
    return report


def findings_by_line(batch):
    """按原行合并展示清洗异常与分析提示，保留既有对账结果。"""
    findings = {row['line']: row for row in batch['findings']}
    alerts = {row['line']: row for row in batch['alerts']}
    for line in sorted(findings.keys() | alerts.keys()):
        row = findings[line] if line in findings else {**alerts[line], 'issues': []}
        yield row, alerts[line]['issues'] if line in alerts else []


def write_markdown(folder, report):
    """只展示行号、计数和受控代码，原始文献与作者信息不进入报告。"""
    stats = report['analysis']
    kind = '模拟样本' if report['synthetic'] else 'OpenAlex 真实样本'
    lines = ['# 论文质量分析', '',
             f"{kind}共 {len(report['batches'])} 批、{report['total']} 行。"
             f"其中 {stats['affected']} 行有问题或提示，{stats['unaffected']} 行无异常。", '',
             '清洗通过 {PASSED} 行，待复核 {REVIEW_REQUIRED} 行，隔离 {ISOLATED} 行，拒绝 {REJECTED} 行。'
             .format(**report['progress']), '',
             '分析提示不改变清洗状态。同一行可以涉及多个问题，同一问题码只计一次。']
    if stats['issue_counts']:
        lines.extend(['', '## 问题定位', '', '| 批次目录 | 原行号 | 清洗状态 | 问题与提示 |',
                      '|---|---:|---|---|'])
        for batch in report['batches']:
            for row, alerts in findings_by_line(batch):
                codes = sorted(row['issues'] + alerts)
                if codes:
                    lines.append(f"| {batch['folder']} | {row['line']} | {row['status']} | {', '.join(codes)} |")
    lines.extend(['', '年度、主领域分别按原行计数。UNKNOWN 表示缺失，INVALID 表示无效，REJECTED 表示拒绝行。'])
    for name, key in [('问题码', 'issue_counts'), ('年度', 'by_year'), ('主领域编码', 'by_field')]:
        if stats[key]:
            lines.extend(['', f'## {name}分布', '', f'| {name} | 行数 |', '|---|---:|'])
            lines.extend(f'| {label} | {count} |' for label, count in sorted(stats[key].items()))
    (folder / 'quality-analysis.md').write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')


def show(report):
    kind = '模拟数据' if report['synthetic'] else 'OpenAlex 真实数据'
    print(f"{kind}  |  {len(report['batches'])} 批  |  {report['total']} 条  |  "
          f"{report['rule']}  |  {report['analysis']['analysis_version']}")
    for batch in report['batches']:
        print(f"{batch['id']}  通过 {batch['progress']['PASSED']} / {batch['total']}")
        if batch['title_lines']:
            print('  清洗副本中标题有变化的行号', ', '.join(map(str, batch['title_lines'])))
        for row, alerts in findings_by_line(batch):
            issues = ', '.join(row['issues'])
            if alerts:
                issues += '  分析提示 ' + ', '.join(alerts)
            paired = f"  {row['imported']} / {row['result']}" if 'result' in row else ''
            print(f"  第 {row['line']:>2} 行  {row['status']:<15} {issues}{paired}")
    print('\n通过 {PASSED}  待复核 {REVIEW_REQUIRED}  隔离 {ISOLATED}  拒绝 {REJECTED}'.format(**report['progress']))
    analysis = report['analysis']
    print(f"含问题或提示 {analysis['affected']} 行，无问题 {analysis['unaffected']} 行")
    for label, key in [('年度', 'by_year'), ('主领域', 'by_field')]:
        counts = sorted(analysis[key].items(), key=lambda item: (-item[1], item[0]))
        suffix = '（仅列前 10 项）' if len(counts) > 10 else ''
        print(f"{label}分布{suffix}", '  '.join(f'{name}={n}' for name, n in counts[:10]))
    print(f"标题变动 {report['changed']['title']} 行，DOI 变动 {report['changed']['doi']} 行")
    if report['comparison']:
        print('已有回执对账（仅核对状态与问题码）', dict(report['comparison']))
    else:
        print('仅执行离线清洗，未提供入库回执。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument('--input', type=Path, help='含 index.json 的 3 号真实交付目录，省略时生成模拟批次')
    inputs.add_argument('--stage2', action='store_true', help='演示二阶段 10 行固定样本及分布报告')
    parser.add_argument('--receipts', type=Path, help='各批次子目录含 import.json 的已保存回执目录')
    parser.add_argument('--year', type=int, default=2026, help='校验基准年，默认 2026')
    parser.add_argument('--output', type=Path, help='指定尚不存在的目录，默认在 runtime/p05-demo 下新建')
    args = parser.parse_args()
    output = args.output or ROOT / 'runtime' / 'p05-demo' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    try:
        report = run_demo(output, args.input, args.receipts, args.year, stage2=args.stage2)
    except ImportError:
        parser.exit(2, '真实批次校验需要后端依赖，请按 README 安装 backend/requirements.txt。\n')
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f'演示未完成，请检查批次、回执与输出路径。{exc}\n')
    show(report)
    print('质量报告', (output / 'quality-analysis.md').resolve())
    print('汇总文件', (output / 'summary.json').resolve())


if __name__ == '__main__':
    main()
