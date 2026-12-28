"""5 号论文元数据清洗。仅读写本地文件，保留原始批次供复核。"""
import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from .quality_analysis import Analysis
from .quality_reconcile import reconcile

RULE_VERSION = 'paper-quality-v1'
PREFIX = {'openalex': 'https://openalex.org/W', 'dblp': 'https://dblp.org/rec/'}
PAPER_TYPES = {'article', 'preprint', 'book-chapter', 'proceedings-article', 'review'}
STATES = ('PASSED', 'REVIEW_REQUIRED', 'ISOLATED', 'REJECTED')
ISOLATE = {'TITLE_MISSING', 'TITLE_INVALID', 'DATE_INVALID', 'URL_INVALID'}
PRIVATE = {'email', 'emails', 'emailaddress', 'contactemail', 'phone', 'phonenumber', 'mobile',
           'mobilephone', 'mobilephonenumber', 'contactphone', 'telephone', 'idcard', 'idcardnumber',
           'idnumber', 'identitynumber', '身份证', '身份证号', '邮箱', '电子邮箱', '电话', '手机号', '手机号码'}


class TitleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden = True
        if tag in ('br', 'p', 'div'):
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.hidden = False


def normalize_title(value):
    if not isinstance(value, str):
        return ''
    parser = TitleParser()
    # 只转换全半角字符，避免把数学上标等兼容字符一并改写。
    text = ''.join(unicodedata.normalize('NFKC', c) if unicodedata.east_asian_width(c) in 'FH'
                   else c for c in value)
    parser.feed(text)
    parser.close()
    return unicodedata.normalize('NFC', ' '.join(''.join(parser.parts).split()))


def strip_private(value, issues):
    if isinstance(value, list):
        return [strip_private(item, issues) for item in value]
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if re.sub(r'[\s_-]', '', key.casefold()) in PRIVATE:
                issues.add('SENSITIVE_FIELD')
            else:
                result[key] = strip_private(item, issues)
        return result
    return value


def valid_url(value):
    if not isinstance(value, str) or re.search(r'[\x00-\x20\\\x7f\s]', value):
        return False
    try:
        url = urlsplit(value)
        return bool(url.scheme == 'https' and url.hostname and url.username is None
                    and url.port != 0 and not re.search(r'[/?#@%]', url.hostname))
    except ValueError:
        return False


def valid_id(value, source):
    if not valid_url(value) or not value.isascii() or len(value) > 255:
        return False
    if not value.startswith(PREFIX[source]):
        return False
    suffix = value.removeprefix(PREFIX[source])
    if source == 'openalex':
        return suffix.isdigit()
    return bool(suffix and not re.search(r'[?#]', suffix) and not {'', '.', '..'} & set(suffix.split('/')))


def publication(work, reference_year, issues):
    year = work.get('publication_year')
    raw = work.get('publication_date')
    if year in (None, ''):
        year = None
    elif isinstance(year, str) and re.fullmatch('[0-9]{4}', year.strip()):
        year = int(year)
    if year is not None and (type(year) is not int or not 1900 <= year <= reference_year + 1):
        issues.add('DATE_INVALID')
        year = None

    if raw in (None, ''):
        return year, None
    try:
        if not isinstance(raw, str) or not re.fullmatch(r'[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?', raw):
            raise ValueError
        # 补位仅用于日历合法性检查，输出保留来源精度。
        parsed = date.fromisoformat(raw + {4: '-01-01', 7: '-01', 10: ''}[len(raw)])
        if not 1900 <= parsed.year <= reference_year + 1 or year not in (None, parsed.year):
            raise ValueError
    except ValueError:
        issues.add('DATE_INVALID')
        return year, None
    return year or parsed.year, raw


def classification(work, source):
    if source == 'dblp':
        return {'version': 'dblp-source-scope-v1', 'primary': 'DBLP:CS', 'path': ['DBLP:CS']}
    topic = work.get('primary_topic')
    if not isinstance(topic, dict):
        return None
    codes = []
    for key in ('domain', 'field', 'subfield', 'topic'):
        node = topic if key == 'topic' else topic.get(key)
        if node is None:
            continue
        if not isinstance(node, dict):
            return None
        identity, name = node.get('id'), node.get('display_name')
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            return None
        if not valid_url(identity) or not identity.startswith('https://openalex.org/'):
            return None
        code = 'OA:' + identity.rsplit('/', 1)[-1]
        if not re.fullmatch(r'OA:[A-Za-z0-9_-]{1,37}', code) or code in codes:
            return None
        codes.append(code)
    return {'version': 'openalex-import-v1', 'primary': codes[-1], 'path': codes}


def validate_metadata(work):
    """按行检查元数据类型，避免异常的标题、作者、机构或来源字段中断整页采集。"""
    def check(obj, key, expected):
        value = obj.get(key)
        if value is not None and not isinstance(value, expected):
            raise ValueError(f'论文元数据字段类型错误：{key}')
        return value

    def objects(obj, key):
        items = check(obj, key, list) or []
        if any(not isinstance(item, dict) for item in items):
            raise ValueError(f'论文元数据列表包含非对象：{key}')
        return items

    check(work, 'title', str)
    location = check(work, 'primary_location', dict) or {}
    check(check(location, 'source', dict) or {}, 'display_name', str)
    check(check(work, 'open_access', dict) or {}, 'is_oa', bool)
    for entry in objects(work, 'authorships'):
        author = check(entry, 'author', dict) or {}
        check(author, 'id', str)
        check(author, 'display_name', str)
        check(entry, 'is_corresponding', bool)
        for institution in objects(entry, 'institutions'):
            for key in ('id', 'display_name', 'country_code', 'type'):
                check(institution, key, str)


def clean_record(work, source, reference_year):
    """返回清洗副本和本行结论。问题码去重，状态取最严重的一项。"""
    issues = set()
    cleaned = strip_private(work, issues)
    # 原始证据留在源文件中，避免把未经清洗的嵌套载荷复制到结果。
    cleaned.pop('_raw_record', None)
    identity = work.get('id')
    if not valid_id(identity, source):
        issues.add('INVALID_SOURCE_ID')
        identity = None
    url = work.get('source_url', identity)
    if 'source_url' in work and not valid_url(url):
        issues.add('URL_INVALID')
        url = None

    title = normalize_title(work.get('title'))
    if not title:
        issues.add('TITLE_MISSING')
    elif not 2 <= len(title) <= 500:
        issues.add('TITLE_INVALID')
    year, published = publication(work, reference_year, issues)
    kind = work.get('type')
    if not isinstance(kind, str) or kind not in PAPER_TYPES:
        issues.add('TYPE_UNKNOWN')
    doi = work.get('doi')
    if isinstance(doi, str):
        doi = re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', doi.strip().lower()) or None
    elif doi is not None:
        issues.add('ID_INVALID')
        doi = None
    field = classification(work, source)
    if field is None:
        issues.add('CLASSIFICATION_REQUIRED')
    cleaned.update(id=identity, source_url=url, title=title or None, publication_year=year,
                   publication_date=published, doi=doi, classification=field,
                   achievement_type=None if 'TYPE_UNKNOWN' in issues else 'paper')
    changed = sorted(key for key in cleaned if cleaned[key] != work.get(key))
    if '_raw_record' in work:
        changed.append('_raw_record')
    if 'SENSITIVE_FIELD' in issues:
        changed.append('sensitive_fields')
    if identity is None:
        status = 'REJECTED'
    elif issues & ISOLATE:
        status = 'ISOLATED'
    else:
        status = 'REVIEW_REQUIRED' if issues else 'PASSED'
    return cleaned, {'external_id': identity, 'status': status, 'issues': sorted(issues),
                     'changed_fields': changed}


def read_manifest(path):
    manifest = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(manifest, dict):
        raise ValueError('清单应为 JSON 对象')
    for key in ('batch_id', 'source', 'license_basis', 'file', 'acquired_at'):
        if not isinstance(manifest.get(key), str) or not manifest[key].strip():
            raise ValueError(f'清单字段无效 {key}')
    if manifest['source'] not in PREFIX or manifest.get('achievement_type') != 'paper':
        raise ValueError('仅支持 OpenAlex、DBLP 单来源论文批次')
    if type(manifest.get('count')) is not int or manifest['count'] < 0:
        raise ValueError('清单 count 应为非负整数')
    if not isinstance(manifest.get('synthetic'), bool):
        raise ValueError('清单 synthetic 应为布尔值')
    try:
        acquired_at = datetime.fromisoformat(manifest['acquired_at'])
    except ValueError:
        raise ValueError('获取时间不是有效的 ISO 8601 时间') from None
    if acquired_at.utcoffset() is None:
        raise ValueError('获取时间必须带时区')
    name = manifest['file']
    if re.search(r'[/\\:\x00]', name) or Path(name).suffix.lower() != '.jsonl':
        raise ValueError('清单 file 应为同目录 JSONL 文件名')
    return manifest


def invalid_number(_):
    raise ValueError('JSON 数字非法')


def decode_record(raw):
    """清洗与入库使用同一 JSONL 解码规则，避免溢出数字或孤立代理字符进入原始证据。"""
    work = json.loads(raw.decode('utf-8'), parse_constant=invalid_number)
    json.dumps(work, ensure_ascii=False, allow_nan=False).encode('utf-8')
    return work


def process_line(raw, manifest, number, year):
    source = manifest['source']
    try:
        work = decode_record(raw)
    except (ValueError, RecursionError):
        error = 'INVALID_JSON'
    else:
        if isinstance(work, dict):
            if work.get('synthetic', False) is not manifest['synthetic']:
                raise ValueError(f'第 {number} 行模拟标志与清单不一致')
            identity = work.get('id')
            if work.get('source', source) != source or any(
                isinstance(identity, str) and identity.startswith(prefix)
                for other, prefix in PREFIX.items() if other != source
            ):
                raise ValueError(f'第 {number} 行来源与清单不一致')
            if valid_id(identity, source):
                try:
                    validate_metadata(work)
                except ValueError:
                    return None, {'external_id': identity, 'status': 'REJECTED',
                                  'issues': ['RECORD_INVALID'], 'changed_fields': []}
            try:
                return clean_record(work, source, year)
            except RecursionError:
                # 极深的嵌套载荷可能可以解码，但无法安全遍历和清洗。
                return None, {'external_id': None, 'status': 'REJECTED',
                              'issues': ['RECORD_TOO_DEEP'], 'changed_fields': []}
        error = 'RECORD_NOT_OBJECT'
    return None, {'external_id': None, 'status': 'REJECTED', 'issues': [error], 'changed_fields': []}


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) + '\n'


def run_batch(path, output, reference_year, import_report=None):
    """先在独立目录生成全批结果，清单和对账校验完成后再交付。"""
    path, output = Path(path), Path(output)
    if type(reference_year) is not int or not 1900 <= reference_year <= 9998:
        raise ValueError('校验基准年须为 1900 至 9998 的整数')
    manifest = read_manifest(path)
    data = path.with_name(manifest['file'])
    if output.exists():
        raise ValueError('请指定尚不存在的输出目录，避免覆盖原件或旧报告')
    output.parent.mkdir(parents=True, exist_ok=True)
    context = {key: manifest[key] for key in ('batch_id', 'source', 'synthetic')}
    context.update(rule_version=RULE_VERSION, reference_year=reference_year)
    progress = dict.fromkeys(STATES, 0)
    analysis = Analysis()
    counts = Counter()
    digest = hashlib.sha256()
    total = 0
    with TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp) / 'result'
        folder.mkdir()
        with (data.open('rb') as stream,
              (folder / 'cleaned.jsonl').open('w', encoding='utf-8', newline='\n') as copies,
              (folder / 'analysis.jsonl').open('w', encoding='utf-8', newline='\n') as analysis_rows,
              (folder / 'issues.jsonl').open('w', encoding='utf-8', newline='\n') as details):
            for total, raw in enumerate(stream, 1):
                if total == 1 and raw.startswith(b'\xef\xbb\xbf'):
                    raise ValueError('请使用无 BOM 的 UTF-8 文件')
                digest.update(raw)
                cleaned, row = process_line(raw, manifest, total, reference_year)
                progress[row['status']] += 1
                counts.update(row['issues'])
                analysis_rows.write(dump(analysis.add(total, cleaned, row)))
                details.write(dump({**context, 'line': total, **row}))
                if cleaned is not None:
                    copies.write(dump({**context, 'line': total, 'status': row['status'], 'record': cleaned}))
        if total != manifest['count']:
            raise ValueError(f"清单声明 {manifest['count']} 行，实际 {total} 行")
        if 'sha256' in manifest and digest.hexdigest() != manifest['sha256']:
            raise ValueError('文件 SHA-256 与清单不一致')
        summary = {**context, 'file': data.name, 'file_sha256': digest.hexdigest(),
                   'acquired_at': manifest['acquired_at'], 'total': total,
                   'progress': progress, 'issue_counts': dict(counts)}
        (folder / 'quality-report.json').write_text(dump(summary), encoding='utf-8')
        analysis_report = {**context, 'file_sha256': digest.hexdigest(), 'progress': progress,
                           **analysis.summary(total)}
        (folder / 'analysis.json').write_text(dump(analysis_report), encoding='utf-8')
        if import_report is not None:
            # Windows PowerShell 5.1 的重定向可能生成带 BOM 的 UTF-16 回执。
            report = json.loads(Path(import_report).read_bytes())
            with (folder / 'issues.jsonl').open(encoding='utf-8') as lines:
                comparison = reconcile(summary, map(json.loads, lines), report)
            (folder / 'reconciliation.json').write_text(dump(comparison), encoding='utf-8')
        folder.rename(output)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--output', required=True, type=Path, help='新的输出目录')
    parser.add_argument('--year', type=int, default=datetime.now(timezone.utc).year, help='校验基准年')
    parser.add_argument('--import-report', type=Path, help='4 号同批次的 JSON 对账报告')
    args = parser.parse_args()
    try:
        report = run_batch(args.manifest, args.output, args.year, args.import_report)
    except (OSError, ValueError) as exc:
        parser.exit(2, f'清洗未完成，{exc}\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
