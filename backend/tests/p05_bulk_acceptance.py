"""5 号与 4 号二阶段导入器的显式联调。准备步骤见 docs/p05-quality.md。"""
from collections import Counter
import gzip
import json
from pathlib import Path
import uuid

import pytest

from app import db, quality
from app.quality_analysis import Analysis

ROOT = Path(__file__).resolve().parents[2]
BULK = ROOT / 'runtime/p05-v2/p04-9e671f8'
INPUT = ROOT / 'runtime/p05-real/input'


@pytest.fixture
def importer(fresh_mysql, monkeypatch):
    """使用固定版本的脚本与内存对象存储，数据库仅限隔离测试库。"""
    assert db.engine().url.database.startswith('aasp_test_')
    if not (BULK / 'backend/tests/test_cloud_collect.py').is_file():
        pytest.fail('请先按 docs/p05-quality.md 导出 4 号采集分支的 9e671f8 版本')
    monkeypatch.syspath_prepend(str(ROOT / 'scripts'))
    monkeypatch.syspath_prepend(str(BULK / 'backend/tests'))
    import test_cloud_collect
    return test_cloud_collect


def replay(importer, lines, target, size):
    archive = importer.bulk.Archive(importer.FakeClient(), 'example')
    run = str(uuid.uuid4())
    params = dict(part='p05-local-replay', year=2026, target=target)

    def process(until):
        return importer.bulk.process(iter(lines), params, run, archive, until, batch_size=size)

    assert process(size)['published'] == size
    done = process(target)
    assert process(target) == done
    with db.engine().connect() as conn:
        refs, point = importer.report(conn, run, target)
        assert point == done
        assert conn.exec_driver_sql('SELECT COUNT(*) FROM achievement').scalar_one() == target
    verified = importer.verify_objects(archive, refs, point=point, part=params['part'], stream=iter(lines))
    assert verified['records'] == target
    assert verified['files'] == done['batches'] == len(archive.client.data)
    positions = sorted(json.loads(raw)['snapshot']['line'] for body in archive.client.data.values()
                       for raw in gzip.decompress(body).splitlines())
    return done, positions


def test_quality_findings_and_bulk_exclusions(importer):
    duplicate = json.loads(importer.sample(3))
    duplicate['authorships'] *= 2
    invalid_date = dict(json.loads(importer.sample(4)), publication_date='2023-02-29')
    lines = [importer.sample(1), importer.sample(2), json.dumps(duplicate).encode(),
             json.dumps(invalid_date).encode(), importer.sample(1), importer.sample(5)]
    analysis = Analysis()
    rows = [analysis.add(n, *quality.process_line(raw, {'source': 'openalex', 'synthetic': False}, n, 2026))
            for n, raw in enumerate(lines, 1)]
    assert analysis.summary(6)['affected'] == 2
    assert rows[2]['issues'] == ['DUPLICATE_AUTHOR']
    assert rows[3]['issues'] == ['DATE_INVALID']
    done, positions = replay(importer, lines, 3, 2)
    assert positions == [1, 2, 6]
    assert done['excluded'] == {'重复作者标识': 1, '日期': 1, '已有来源或DOI': 1}
    assert done['dedup'] == {'cross_batch_source': 1}


def test_real_batches_match_stored_distribution(importer, tmp_path):
    """真实批次重新编号为一条本地输入流，原始批内行号保留在各批报告。"""
    from verify_papers import verify
    verify(INPUT, ROOT / 'runtime/openalex-cache')
    index = json.loads((INPUT / 'index.json').read_bytes())
    lines = []
    analysis = Analysis()
    for name in index['batches']:
        manifest = INPUT / name / 'manifest.json'
        before = (manifest.parent / 'records.jsonl').read_bytes()
        quality.run_batch(manifest, tmp_path / name, 2026)
        analysis.merge(json.loads((tmp_path / name / 'analysis.json').read_bytes()))
        assert (manifest.parent / 'records.jsonl').read_bytes() == before
        lines.extend(before.splitlines())
    assert len(lines) == 500
    stats = analysis.summary(500)
    done, positions = replay(importer, lines, 500, 50)
    assert positions == list(range(1, 501))
    assert done['batches'] == 10 and not sum(done['excluded'].values())
    with db.engine().connect() as conn:
        rows = conn.exec_driver_sql(
            'SELECT a.year, f.code FROM achievement a JOIN research_field f ON f.id=a.primary_field_id'
        ).all()
    assert Counter(str(row.year) for row in rows) == stats['by_year']
    assert Counter(row.code for row in rows) == stats['by_field']
