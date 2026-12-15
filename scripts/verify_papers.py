"""校验 3 号交付目录。提供缓存时从固定快照离线复现并比对所有记录。"""
import argparse
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from collect_papers import BASE, PARTS, collect, digest, exclusion


def verify(root, cache=None):
    index = json.loads((root / 'index.json').read_text(encoding='utf-8'))
    total = index['selected']
    if type(total) is not int or not 1 <= total <= 500:
        raise ValueError('总数无效')
    names = [f'openalex-20261014-{i + 1:03d}' for i in range((total + 49) // 50)]
    if names != index['batches'] or sorted(p.name for p in root.glob('openalex-*')) != names:
        raise ValueError('目录与批次索引不一致')
    if (root / 'failures.jsonl').stat().st_size:
        raise ValueError('采集有失败，请先检查日志')
    for part, checksum in PARTS.items():
        source = index['sources'][part]
        if source['url'] != BASE + part or source['sha256'] != checksum:
            raise ValueError('来源或分片摘要不符')
        if datetime.fromisoformat(source['acquired_at']).tzinfo is None:
            raise ValueError('缺少时区')
    ids, dois = set(), set()
    for name in names:
        folder = root / name
        manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
        data = (folder / 'records.jsonl').read_bytes()
        lines = data.decode('utf-8').split('\n')
        if lines.pop() or len(lines) != min(50, total - len(ids)):
            raise ValueError(f'{name} 行数或末尾换行异常')
        if (manifest['batch_id'] != name or manifest['file'] != 'records.jsonl'
                or manifest['source'] != 'openalex' or manifest['achievement_type'] != 'paper'
                or manifest['synthetic'] is not False or 'CC0' not in manifest['license_basis']
                or manifest['count'] != len(lines) or manifest['sha256'] != digest(data)):
            raise ValueError(f'{name} 清单或文件摘要不符')
        times = []
        for number, line in enumerate(lines, 1):
            record = json.loads(line)
            ref = record['snapshot']
            source = index['sources'][ref['part']]
            times.append(source['acquired_at'])
            if (ref['part'] not in PARTS or not 1 <= ref['line'] <= source['lines']
                    or record['synthetic'] is not False or record['source_url'] != record['id']
                    or exclusion(record) or record['id'] in ids or record['doi'].lower() in dois):
                raise ValueError(f'{name} 第 {number} 行内容异常或重复')
            ids.add(record['id'])
            dois.add(record['doi'].lower())
        if manifest['acquired_at'] != max(times):
            raise ValueError(f'{name} 采集时间不符')
    if cache:
        with TemporaryDirectory() as tmp:
            replay = Path(tmp) / 'replay'
            collect(replay, cache, total, True)
            for name in names:
                if (root / name / 'records.jsonl').read_bytes() != (replay / name / 'records.jsonl').read_bytes():
                    raise ValueError(f'{name} 与快照不一致')
    print(f'校验通过，共 {len(ids)} 个独立作品、{len(dois)} 个独立 DOI，快照复现={bool(cache)}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--cache', type=Path)
    args = parser.parse_args()
    verify(args.root, args.cache)
