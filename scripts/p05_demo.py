"""离线演示 5 号清洗，按需读取已保存的 4 号导入回执。"""
import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from p05_sample import make_sample

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from app.quality import RULE_VERSION, run_batch


def read(path):
    return json.loads(path.read_bytes())


def run_demo(output, source=None, receipts=None, year=2026):
    if output.exists():
        raise ValueError('请使用新的输出目录')
    if source is None and receipts is not None:
        raise ValueError('回执目录必须配合真实批次目录使用')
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
            make_sample(sample)
            inputs = [(sample / 'manifest.json', None)]
        else:
            inputs = [(source / name / 'manifest.json', receipts / name / 'import.json' if receipts else None)
                      for name in names]

        progress, issues, comparisons = Counter(), Counter(), Counter()
        changed = Counter()
        batches = []
        for number, (manifest, receipt) in enumerate(inputs, 1):
            folder = work / f'batch-{number:03d}'
            summary = run_batch(manifest, folder, year, receipt)
            progress.update(summary['progress'])
            issues.update(summary['issue_counts'])
            comparison = read(folder / 'reconciliation.json') if receipt else None
            if comparison:
                comparisons.update(comparison['comparison'])
            details = []
            title_lines = []
            for line in (folder / 'issues.jsonl').read_bytes().splitlines():
                row = json.loads(line)
                changed.update(row['changed_fields'])
                if 'title' in row['changed_fields']:
                    title_lines.append(row['line'])
                # 汇总只列问题行或对账差异，完整明细留在每批自己的目录。
                item = {key: row[key] for key in ('line', 'status', 'issues')}
                if comparison:
                    match = comparison['rows'][row['line'] - 1]
                    item.update(result=match['result'], imported=match['import_status'])
                if row['issues'] or item.get('result') in ('RULE_MAPPING', 'DIFFERENT'):
                    details.append(item)
            batches.append({'id': summary['batch_id'], 'folder': folder.name, 'total': summary['total'],
                            'progress': summary['progress'], 'sha256': summary['file_sha256'],
                            'title_lines': title_lines,
                            'comparison': comparison['comparison'] if comparison else {}, 'findings': details})

        report = dict(synthetic=source is None, rule=RULE_VERSION, year=year, total=sum(progress.values()),
                      progress=progress, issues=issues, changed=changed, comparison=comparisons, batches=batches)
        (work / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        work.rename(output)
    return report


def show(report):
    kind = '模拟数据' if report['synthetic'] else 'OpenAlex 真实数据'
    print(f"{kind}  |  {len(report['batches'])} 批  |  {report['total']} 条  |  {report['rule']}")
    for batch in report['batches']:
        print(f"{batch['id']}  通过 {batch['progress']['PASSED']} / {batch['total']}")
        if batch['title_lines']:
            print('  清洗副本中标题有变化的行号', ', '.join(map(str, batch['title_lines'])))
        for row in batch['findings']:
            issues = ', '.join(row['issues']) or '无清洗问题'
            paired = f"  {row['imported']} / {row['result']}" if 'result' in row else ''
            print(f"  第 {row['line']:>2} 行  {row['status']:<15} {issues}{paired}")
    print('\n通过 {PASSED}  待复核 {REVIEW_REQUIRED}  隔离 {ISOLATED}  拒绝 {REJECTED}'.format(**report['progress']))
    print(f"标题变动 {report['changed']['title']} 行，DOI 变动 {report['changed']['doi']} 行")
    if report['comparison']:
        print('已有回执对账（仅核对状态与问题码）', dict(report['comparison']))
    else:
        print('仅执行离线清洗，未提供入库回执。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, help='含 index.json 的 3 号真实交付目录，省略时生成模拟批次')
    parser.add_argument('--receipts', type=Path, help='各批次子目录含 import.json 的已保存回执目录')
    parser.add_argument('--year', type=int, default=2026, help='校验基准年，默认 2026')
    parser.add_argument('--output', type=Path, help='指定尚不存在的目录，默认在 runtime/p05-demo 下新建')
    args = parser.parse_args()
    output = args.output or ROOT / 'runtime' / 'p05-demo' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    try:
        report = run_demo(output, args.input, args.receipts, args.year)
    except ImportError:
        parser.exit(2, '真实批次校验需要后端依赖，请按 README 安装 backend/requirements.txt。\n')
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f'演示未完成，请检查批次、回执与输出路径。{exc}\n')
    show(report)
    print('汇总文件', (output / 'summary.json').resolve())


if __name__ == '__main__':
    main()
