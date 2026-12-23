"""论文批次的离线质量分析，不参与发布决策或回执对账。"""
from collections import Counter

VERSION = 'paper-analysis-v2'


def author_alerts(authorships):
    """同一行内按来源作者 ID 判断重复，不用姓名合并同名作者。"""
    if not authorships:
        return {'AUTHORS_MISSING'}
    alerts = set()
    seen = set()
    for entry in authorships:
        author = entry.get('author') or {}
        identity = (author.get('id') or '').strip()
        if not identity or not (author.get('display_name') or '').strip():
            alerts.add('AUTHOR_INCOMPLETE')
        if identity:
            if identity in seen:
                alerts.add('DUPLICATE_AUTHOR')
            seen.add(identity)
    return alerts


class Analysis:
    def __init__(self):
        self.by_year = Counter()
        self.by_field = Counter()
        self.issue_counts = Counter()
        self.affected = 0

    def add(self, line, cleaned, row):
        """每个物理行恰好占一个年度桶和一个主领域桶，坏行也可追溯。"""
        issues = set(row['issues'])
        if row['status'] == 'REJECTED':
            year = field = 'REJECTED'
        else:
            issues.update(author_alerts(cleaned.get('authorships')))
            if 'DATE_INVALID' in issues:
                year = 'INVALID'
            elif cleaned['publication_year'] is None:
                year = 'UNKNOWN'
                issues.add('YEAR_MISSING')
            else:
                year = str(cleaned['publication_year'])

            if cleaned['classification']:
                field = cleaned['classification']['primary']
            elif cleaned.get('primary_topic') is None:
                field = 'UNKNOWN'
            else:
                field = 'INVALID'
                issues.add('CLASSIFICATION_INVALID')

        self.by_year[year] += 1
        self.by_field[field] += 1
        self.issue_counts.update(issues)
        if issues:
            self.affected += 1
        return {'line': line, 'status': row['status'], 'issues': sorted(issues),
                'year': year, 'field': field}

    def merge(self, report):
        self.by_year.update(report['by_year'])
        self.by_field.update(report['by_field'])
        self.issue_counts.update(report['issue_counts'])
        self.affected += report['affected']

    def summary(self, total):
        if sum(self.by_year.values()) != total or sum(self.by_field.values()) != total:
            raise ValueError('质量分析的年度或领域计数与输入行数不符')
        return {'analysis_version': VERSION, 'total': total, 'affected': self.affected,
                'unaffected': total - self.affected, 'issue_counts': dict(self.issue_counts),
                'by_year': dict(self.by_year), 'by_field': dict(self.by_field)}
