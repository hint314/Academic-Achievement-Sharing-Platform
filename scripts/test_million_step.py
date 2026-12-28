"""仅在本地运行。使用 SQLite 和模拟进程，不连接云端。"""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import gzip
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch
import uuid

from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine

import million_step as m
from openalex_publish import unseen


class TestStep(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.d = dict(before=500000, target=50000, verified=0, run=str(uuid.uuid4()),
                      window_start=(self.now - timedelta(hours=1)).isoformat(),
                      window_end=(self.now + timedelta(hours=3)).isoformat(),
                      year=self.now.year, part='updated_date=2026-10-14/part_0001.gz', sha256='a'*64,
                      rds=dict(instance='fixture', schema='fixture', server_uuid=str(uuid.uuid4()), total_gb=40,
                               free_gb=16, auto_extend=False, at=self.now.isoformat()),
                      **dict.fromkeys(m.GATES, True))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)

    def test_capacity(self):
        self.assertEqual(m.plan(self.d, self.now), (1000, 16))
        for bad in [None, 15.99, float('nan'), 41, True]:
            self.d['rds']['free_gb'] = bad
            with self.assertRaises(ValueError):
                m.plan(self.d, self.now)

    def test_auto_extension_requires_boolean(self):
        for bad in (0, 1, 'false', None):
            with self.subTest(bad=bad), self.assertRaisesRegex(m.PreflightError, '自动扩容'):
                m.plan(dict(self.d, rds=dict(self.d['rds'], auto_extend=bad)), self.now)

    def test_preflight_errors_hide_untrusted_details(self):
        ticket = self.path / 'ticket.json'
        ticket.write_text('{}')
        for error, visible in [(m.PreflightError('容量不足'), True), (ValueError('内部详情'), False)]:
            output = io.StringIO()
            with patch.object(m.sys, 'argv', ['test', str(ticket)]), redirect_stderr(output), \
                    patch.object(m, 'plan', side_effect=error):
                self.assertEqual(m.main(), 2)
            self.assertIn('BLOCKED', output.getvalue())
            self.assertEqual(str(error) in output.getvalue(), visible)

    def test_window(self):
        for hours in [-2, 3]:
            with self.assertRaises(ValueError):
                m.window(self.d, self.now + timedelta(hours=hours), False)
        closing = self.now + timedelta(hours=2)
        with self.assertRaisesRegex(ValueError, '只允许对账'):
            m.window(self.d, closing, True)
        self.assertEqual(m.window(self.d, closing, False), 3600)

    def test_timestamp(self):
        for minutes in [-1, 16]:
            with self.assertRaises(ValueError):
                m.plan(self.d, self.now + timedelta(minutes=minutes))

    def test_flags_and_limits(self):
        for key, value in [*dict.fromkeys(m.GATES, False).items(), ('part', '../x.gz'),
                           ('target', 50001), ('before', 999999), ('verified', 50000),
                           ('before', 499999), ('year', 2020), ('sha256', 'bad'), ('target', True)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                m.plan({**self.d, key: value}, self.now)

    def test_no_dispatch_by_default(self):
        path = self.path / 'ticket.json'
        with patch.object(m, 'run_step') as runner, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            for data, args, expected in [(self.d, [], 0), ({}, [], 2), (self.d, ['--execute-one', 'x'], 2)]:
                path.write_text(json.dumps(data))
                with patch.object(m.sys, 'argv', ['test', str(path), *args]):
                    self.assertEqual(m.main(), expected)
            runner.assert_not_called()

    def test_million(self):
        steps = 0
        while self.d['before'] < 1000000:
            stop, _ = m.plan(self.d, self.now)
            self.assertTrue(0 < stop - self.d['verified'] <= 10000)
            steps += 1
            if stop == 50000:
                self.d.update(before=self.d['before'] + stop, verified=0)
            else:
                self.d['verified'] = stop
        self.assertEqual((steps, self.d['before']), (60, 1000000))
        with self.assertRaises(ValueError):
            m.plan(self.d, self.now)

    def test_resume(self):
        self.d.update(verified=1000)
        calls = []
        m.advance(self.d, 11000, 3000, 'FAILED', lambda name, args: calls.append((name, args)))
        self.assertEqual([n for n, _ in calls], ['cloud_collect', 'verify_cloud'])
        self.assertEqual(calls[0][1][-4:], ['--target', '50000', '--until', '11000'])
        calls.clear()
        m.advance(self.d, 11000, 11000, 'PAUSED', lambda name, args: calls.append((name, args)))
        self.assertEqual(calls, [('verify_cloud', ['--expected', '11000'])])

    def test_stop(self):
        call = Mock(side_effect=RuntimeError)
        for count, state in [(300, 'RUNNING'), (1001, 'PAUSED'), (1000, 'FAILED')]:
            with self.assertRaises(ValueError):
                m.advance(self.d, 1000, count, state, call)
        call.assert_not_called()
        with self.assertRaises(RuntimeError):
            m.advance(self.d, 1000, 0, None, call)
        self.assertEqual(call.call_count, 1)

    def test_database_guards(self):
        c, db = MagicMock(), Mock()
        c.engine.return_value.connect.return_value.__enter__.return_value = db
        cfg = self.d['rds']
        def sql(query):
            row = Mock()
            row.one.return_value = (cfg['server_uuid'], 'fixture')
            row.scalar_one.return_value = 1
            return row
        db.exec_driver_sql.side_effect = sql
        db.execute.return_value.scalar_one.return_value = 1
        with self.assertRaisesRegex(ValueError, '并行任务'):
            m.inspect(c, self.d, 'bucket')
        db.execute.return_value.scalar_one.return_value = 0
        db.execute.return_value.first.return_value = None
        self.assertEqual(m.inspect(c, self.d, 'bucket'), (0, None))
        cfg['schema'] = 'other'
        with self.assertRaisesRegex(ValueError, '实例身份'):
            m.inspect(c, self.d, 'bucket')

    def test_no_deployment_settings(self):
        with patch.object(m, 'ROOT', Path('.')), patch.object(m.subprocess, 'run') as runner:
            with self.assertRaisesRegex(ValueError, '绝对路径'):
                m.run_step(self.d, 1000)
            runner.assert_not_called()

    def test_verify_retry(self):
        cache = self.path.resolve()
        old = cache / 'scale500'
        old.mkdir()
        (old / 'lock').touch()
        data = cache / 'scale1000'
        data.mkdir()
        part = self.d['part']
        source = data / part.replace('/', '_')
        source.write_bytes(b'example')
        self.d['sha256'] = m.digest(source)
        entry = dict(url='s3://openalex/data/jsonl/works/' + part, meta=dict(content_length=7))
        (data / 'manifest.json').write_text(json.dumps(dict(files=[entry])))
        started, sent = (0, None), (1000, 'PAUSED')
        runner = Mock(side_effect=[None, m.subprocess.TimeoutExpired('verify_cloud', 60), None])
        with (patch.multiple(m, CACHE=data, CURRENT=cache, ROOT=cache, HASHES={}, health=Mock(),
                             inspect=Mock(side_effect=[started, started, sent, sent, sent]),
                             available=Mock(return_value=True)),
              patch.dict(m.sys.modules, fcntl=Mock(LOCK_EX=2, LOCK_NB=4), cloud_collect=Mock()),
              patch.object(m.sys, 'path', m.sys.path.copy()),
              patch.dict(m.os.environ, BUCKET='test', DATABASE_URL='test', AASP_MILLION_INSTANCE='fixture'),
              patch.object(m.os, 'getuid', create=True, return_value=1),
              patch.object(m.os, 'umask'), patch.object(m.subprocess, 'run', runner),
              redirect_stdout(io.StringIO())):
            with self.assertRaises(m.subprocess.TimeoutExpired):
                m.run_step(self.d, 1000)
            self.assertFalse((data / '501000.verified').exists())
            self.d['window_end'] = (self.now + timedelta(minutes=30)).isoformat()
            m.run_step(self.d, 1000)
            self.assertTrue((data / '501000.verified').exists())
            with self.assertRaises(ValueError):
                m.run_step(self.d, 1000)
            self.assertEqual([call.args[0][2] for call in runner.call_args_list],
                             ['scripts/cloud_collect.py', 'scripts/verify_cloud.py', 'scripts/verify_cloud.py'])
            self.assertEqual(len(list(data.glob('*.log'))), 3)
            self.assertLessEqual(runner.call_args_list[0].kwargs['timeout'], 7200)
            self.assertLessEqual(runner.call_args_list[-1].kwargs['timeout'], 1800)

    def test_health_and_space(self):
        with patch.object(m.shutil, 'disk_usage', return_value=SimpleNamespace(free=15 * 1024**3)):
            with self.assertRaisesRegex(ValueError, 'ECS'):
                m.health(500000)
        with (patch.object(m.shutil, 'disk_usage', return_value=SimpleNamespace(free=16 * 1024**3)),
              patch.object(m.urllib.request, 'build_opener') as build):
            build.return_value.open.side_effect = [io.BytesIO(b'{"status":"ok"}'), io.BytesIO(b'{"total":499999}')]
            with self.assertRaisesRegex(ValueError, '公开总数'):
                m.health(500000)
            build.return_value.open.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                m.health(500000)

    def test_dedup(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        meta = MetaData()
        src = Table('source_record', meta, Column('id', Integer), Column('source_id', Integer),
                    Column('external_id', String))
        paper = Table('achievement', meta, Column('id', Integer), Column('achievement_type', String),
                      Column('canonical_key', String))
        meta.create_all(engine)
        with engine.begin() as db:
            db.execute(src.insert().values(id=1, source_id=1, external_id='old'))
            db.execute(paper.insert().values(id=1, achievement_type='paper', canonical_key='old'))
        with engine.connect() as db:
            proxy = Mock(wraps=db)
            proxy.exec_driver_sql = Mock()
            wrapper = Mock()
            wrapper.connect.return_value.__enter__ = Mock(return_value=proxy)
            wrapper.connect.return_value.__exit__ = Mock(return_value=False)
            c = SimpleNamespace(now=lambda: self.now, engine=lambda: wrapper, tables=lambda: meta.tables,
                                unseen=unseen, candidate=lambda raw, *_: ((json.loads(raw), b''), None))
            path = self.path / 'sample.gz'
            with gzip.open(path, 'wt') as f:
                for key, doi in [('old', 'x'), ('x', 'old')] + [('a', 'b')] * 998 + [('a','c'), ('d','b'), ('e','f')]:
                    print(json.dumps(dict(id=key, doi=doi)), file=f)
            self.assertTrue(m.available(c, path, 'part', 2, self.d))
            self.assertFalse(m.available(c, path, 'part', 3, self.d))


if __name__ == '__main__':
    unittest.main()
