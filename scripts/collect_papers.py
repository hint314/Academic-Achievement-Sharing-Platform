"""3 号独立采集入口：从固定 OpenAlex 公开快照生成可追溯的单来源批次。"""
import argparse
import gzip
import hashlib
import json
import random
import re
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from app.collect import TYPE_FIELDS, network_proxy, open_abstract

BASE = 'https://openalex.s3.amazonaws.com/data/jsonl/works/'
# 固定分片及内容摘要，防止季度快照轮换后重跑得到另一批论文。
PARTS = {
    'updated_date=2026-08-19/part_0001.gz': '01fe4ab9339dc6e2a704913a7f20c75e6ebb8610f1c8a443572f1d498f860ab9',
    'updated_date=2026-07-26/part_0000.gz': 'e962fe25226916ee5d63574da80c45bdf25c29e67aa06dc02f27bc921c8cf8cd',
}
SEED = 20261215


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')


def fetch(cache, part, offline):
    path = cache / part
    if not path.exists():
        if offline:
            raise FileNotFoundError(part)
        response = httpx.get(BASE + part, proxy=network_proxy(), timeout=90,
                             headers={'User-Agent': 'AASP-course-project/0.1 (metadata-only)'})
        response.raise_for_status()
        if digest(response.content) != PARTS[part]:
            raise ValueError('远端分片摘要变化，请核对官方清单')
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as stream:
            stream.write(response.content)
    if digest(path.read_bytes()) != PARTS[part]:
        raise ValueError('缓存摘要不符，请改用完整的快照副本')
    return path


def named(entity, limit):
    return (entity and entity.get('id') and entity.get('display_name')
            and len(entity['display_name']) <= limit)


def exclusion(work):
    if work.get('type') != 'article' or work.get('is_retracted') or work.get('is_paratext'):
        return '非目标类型、撤稿或附属材料'
    if not re.fullmatch(r'https://openalex.org/W\d+', work.get('id') or ''):
        return '作品标识'
    doi = work.get('doi') or ''
    if not (re.fullmatch(r'https://doi.org/10\.\d{4,9}/\S+', doi) and doi.isascii() and len(doi) <= 255):
        return 'DOI'
    if not 2 <= len((work.get('title') or '').strip()) <= 500:
        return '题名'
    try:
        year = date.fromisoformat(work.get('publication_date') or '').year
    except ValueError:
        return '日期'
    if year != work.get('publication_year') or not 1900 <= year <= date.today().year:
        return '年份'
    topic = work.get('primary_topic') or {}
    if not all(named(item, 100) for item in (topic, topic.get('domain'), topic.get('field'), topic.get('subfield'))):
        return '分类'
    if not named((work.get('primary_location') or {}).get('source'), 255):
        return '来源'
    authors = work.get('authorships') or []
    if not 1 <= len(authors) <= 20 or not all(named(a.get('author'), 100) for a in authors):
        return '作者'
    if len({a['author']['id'] for a in authors}) != len(authors):
        return '重复作者标识'
    for author in authors:
        items = author.get('institutions')
        if not items or not all(named(i, 255) and i.get('type') and i.get('country_code') for i in items):
            return '机构'
        if len({i['id'] for i in items}) != len(items):
            return '重复机构'
    return None


def project(work, part, line, *, legacy=False):
    # 仅保留导入所需的公开元数据，原始文本通过分片和行号回查。
    result = {key: work.get(key) for key in TYPE_FIELDS.split(',')}
    result['authorships'] = [{
        'author': {k: item['author'][k] for k in ('id', 'display_name')},
        'is_corresponding': bool(item.get('is_corresponding')),
        'institutions': [{k: inst.get(k) for k in ('id', 'display_name', 'country_code', 'type')}
                         for inst in item['institutions']],
    } for item in work['authorships']]
    source = work['primary_location']['source']
    result['primary_location'] = {'source': {k: source[k] for k in ('id', 'display_name')}}
    # 旧证据没有摘要索引，重放时必须保持原始字段集合。
    if legacy or not open_abstract(work):
        result.pop('abstract_inverted_index', None)
    else:
        result['primary_location']['license'] = work['primary_location']['license']
    result['open_access'] = {'is_oa': (work.get('open_access') or {}).get('is_oa')}
    result['synthetic'] = False
    result['source_url'] = work['id']
    result['snapshot'] = {'part': part, 'line': line}
    return result


def collect(output, cache, count, offline):
    output.mkdir(parents=True, exist_ok=False)
    papers = []
    ids, dois = set(), set()
    excluded = Counter()
    sources = {}
    failures = output / 'failures.jsonl'
    with failures.open('x', encoding='utf-8', newline='\n') as log:
        for part, checksum in PARTS.items():
            try:
                path = fetch(cache, part, offline)
                acquired = datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat()
                lines = 0
                with gzip.open(path, 'rt', encoding='utf-8') as stream:
                    for lines, raw in enumerate(stream, 1):
                        work = json.loads(raw)
                        reason = exclusion(work)
                        if reason:
                            excluded[reason] += 1
                            continue
                        doi = work['doi'].lower()
                        if work['id'] in ids or doi in dois:
                            excluded['重复标识'] += 1
                            continue
                        papers.append(project(work, part, lines))
                        ids.add(work['id'])
                        dois.add(doi)
                sources[part] = {'url': BASE + part, 'sha256': checksum, 'lines': lines, 'acquired_at': acquired}
            except (OSError, EOFError, ValueError, httpx.HTTPError) as error:
                event = {'url': BASE + part, 'time': datetime.now().astimezone().isoformat(),
                         'error': type(error).__name__}
                if isinstance(error, httpx.HTTPStatusError):
                    event.update(status=error.response.status_code, retry_after=error.response.headers.get('retry-after'))
                log.write(json.dumps(event) + '\n')
                raise SystemExit(f'采集已停止，详见 {failures}') from None
        if len(papers) < count:
            log.write(json.dumps({'error': 'insufficient_records', 'eligible': len(papers), 'requested': count}) + '\n')
            raise SystemExit(f'符合条件的论文只有 {len(papers)} 条，未发布批次')
    random.Random(SEED).shuffle(papers)
    selected = papers[:count]
    batches = []
    for offset in range(0, count, 50):
        group = selected[offset:offset + 50]
        name = f'openalex-20261014-{offset // 50 + 1:03d}'
        directory = output / name
        directory.mkdir()
        payload = ''.join(json.dumps(record, ensure_ascii=False) + '\n' for record in group).encode('utf-8')
        (directory / 'records.jsonl').write_bytes(payload)
        manifest = {
            'batch_id': name, 'source': 'openalex', 'achievement_type': 'paper',
            'acquired_at': max(sources[r['snapshot']['part']]['acquired_at'] for r in group),
            'count': len(group), 'license_basis': 'OpenAlex CC0 1.0 https://help.openalex.org/access/pricing/',
            'synthetic': False, 'file': 'records.jsonl', 'sha256': digest(payload),
        }
        write_json(directory / 'manifest.json', manifest)
        batches.append(name)
    report = {'snapshot_date': '2026-10-14', 'sources': sources, 'excluded': excluded,
              'eligible': len(papers), 'selected': count, 'seed': SEED, 'batches': batches}
    write_json(output / 'index.json', report)
    print(f'候选 {len(papers)}，交付 {count}，共 {len(batches)} 批')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='指定尚不存在的交付目录')
    parser.add_argument('--cache', type=Path, default=ROOT / 'runtime' / 'openalex-cache')
    parser.add_argument('--offline', action='store_true', help='仅使用本地缓存')
    parser.add_argument('--count', type=int, choices=range(1, 501), metavar='1-500', default=500)
    args = parser.parse_args()
    collect(args.output, args.cache, args.count, args.offline)
