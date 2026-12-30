"""只使用临时文件、模拟的主线和系统服务。"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, call

import publish as cd


class Guards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.old = self.root / 'releases' / ('a' * 7)
        self.new = self.old.parent / ('b' * 40)
        self.old.mkdir(parents=True)
        self.new.mkdir()
        self.proxy = self.root / 'proxy'
        self.proxy.write_bytes(cd.PRIMARY)
        cfg = patch.multiple(cd, CONTROL=self.root, ROOT=self.root, CURRENT=self.old,
                             PROXY_FILES=(self.proxy,))
        cfg.start()
        self.addCleanup(cfg.stop)
        for name in ('api', 'git', 'private_json', 'healthy', 'probe', 'active_candidate',
                     'route', 'drain', 'activate', 'subprocess.run'):
            mock = patch('publish.' + name)
            setattr(self, name.split('.')[-1], mock.start())
            self.addCleanup(mock.stop)
        self.active_candidate.return_value = True

    def test_pending_before_network(self):
        (self.root / 'pending').touch()
        cd.publish()
        self.api.assert_not_called()
        self.run.assert_not_called()

    def test_pause_before_network(self):
        (self.root / 'paused').touch()
        cd.publish()
        self.api.assert_not_called()
        self.run.assert_not_called()

    def test_no_protection(self):
        self.api.return_value = {'commit': {'sha': self.new.name}, 'protected': False}
        with patch.object(cd, 'eligible', return_value=True):
            self.assertTrue(cd.checked_main(self.new.name))
            self.assertFalse(cd.checked_main('other'))
        with patch.object(cd, 'eligible', return_value=False):
            cd.publish()
            self.git.assert_not_called()

    def test_ci_required_for_direct_push(self):
        self.api.return_value = {'commit': {'sha': self.new.name}}
        with patch.object(cd, 'eligible', return_value=False) as ci:
            cd.publish()
            ci.assert_called_once_with(self.new.name)
        self.git.assert_not_called()

    def test_retry_then_release_once(self):
        self.api.side_effect = TimeoutError()
        with patch('publish.time.sleep', side_effect=lambda _: setattr(self.api, 'side_effect', None)) as wait:
            self.run_local_release('release')
        wait.assert_called_once_with(2)
        self.activate.assert_called_once_with(self.new)

    def test_retry_rejects_moved_head(self):
        self.api.return_value = {'commit': {'sha': self.new.name}}
        self.git.side_effect = [ConnectionResetError(), '', 'c' * 40]
        with (patch('publish.time.sleep'), patch.object(cd, 'eligible', return_value=True),
              patch.object(cd, 'build') as build, self.assertRaisesRegex(RuntimeError, '正在更新')):
            cd.publish()
        build.assert_not_called()
        self.activate.assert_not_called()

    def test_docs_only(self):
        self.api.return_value = {'commit': {'sha': self.new.name}}
        self.git.side_effect = ['', self.new.name, 'a' * 40, '', cd.WORKFLOW, '', '']
        with patch.object(cd, 'eligible', return_value=True), patch.object(cd, 'build') as build:
            cd.publish()
            build.assert_not_called()
        self.assertEqual(self.git.call_args_list[0].args, ('sync-main', self.new.name))
        self.assertIn('backend/maintenance', self.git.call_args.args)
        self.run.assert_not_called()

    def interrupt(self):
        cd.journal(self.old, self.new, {self.proxy: cd.PRIMARY})
        self.private_json.return_value = json.loads((self.root / 'pending').read_bytes())
        self.proxy.write_bytes(cd.STAGED)
        cd.CURRENT = self.new

    def test_interrupted_switch(self):
        self.interrupt()
        cd.recover()
        self.activate.assert_called_once_with(self.old)
        self.assertEqual([c.args[1] for c in self.route.call_args_list], [True, False])
        self.assertEqual(self.drain.call_args_list, [call(8000), call(18002)])
        self.assertTrue((self.root / 'paused').exists())
        self.assertFalse((self.root / 'pending').exists())
        cd.recover()
        self.activate.assert_called_once()

    def test_unavailable_candidate(self):
        self.interrupt()
        self.probe.side_effect = [ConnectionRefusedError(), True]
        cd.recover()
        self.activate.assert_called_once_with(self.old)
        self.assertEqual(self.route.call_args.args[1], False)

    def test_recovery_failed(self):
        self.interrupt()
        self.activate.side_effect = RuntimeError('启动失败')
        with self.assertRaisesRegex(RuntimeError, '启动失败'):
            cd.recover()
        self.assertTrue((self.root / 'pending').exists())
        self.assertTrue((self.root / 'paused').exists())
        self.run.assert_not_called()
        self.assertTrue(self.route.call_args.args[1])

    def test_concurrent_edit(self):
        self.interrupt()
        self.proxy.write_bytes(b'other')
        with self.assertRaisesRegex(RuntimeError, '代理'):
            cd.recover()
        self.activate.assert_not_called()
        self.route.assert_not_called()
        self.run.assert_not_called()

    def test_unknown_version(self):
        self.interrupt()
        cd.CURRENT = self.root
        with self.assertRaisesRegex(RuntimeError, '版本'):
            cd.recover()
        self.run.assert_not_called()

    def test_workflow_pin(self):
        raw = (Path(__file__).resolve().parents[1] / '.github/workflows/verify.yml').read_bytes()
        raw = raw.replace(b'\r\n', b'\n')
        self.assertEqual(hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest(), cd.WORKFLOW)

    def test_public_contract(self):
        web = self.new / 'web'
        (web / 'assets').mkdir(parents=True)
        page = b'<script src="/assets/index.js"></script>'
        (web / 'index.html').write_bytes(page)
        (web / 'assets/index.js').write_bytes(b'js')
        self.private_json.return_value = {'host': '127.0.0.1'}
        replies = {'/api/admin/accounts': (401, b''), '/api/auth/me': (401, b''), '/api/statistics': (200, b'{"total":1}'),
                   '/api/achievements?achievement_type=paper&page_size=1': (200, b'{"items":[{"id":1}]}'),
                   '/api/achievements/1': (200, b'{"id":1}'), '/assets/index.js': (200, b'js')}
        replies.update({x: (200, page) for x in ['/', '/welcome', '/overview', '/achievements/1']})
        with patch('http.client.HTTPSConnection') as conn:
            response = conn.return_value.getresponse.return_value

            def request(method, path, **kwargs):
                self.assertFalse(kwargs.get('headers'))
                self.assertEqual(method, 'GET')
                result = replies.get(path, (404, b''))
                response.status, response.read.return_value = result

            conn.return_value.request.side_effect = request
            cd.guest_check(self.new)
            for path, result in [('/', (401, b'')), ('/welcome', (404, b'')), ('/api/admin/accounts', (200, b'')),
                                 ('/assets/index.js', (200, b'bad')), ('/api/statistics', (200, b'{"total":0}'))]:
                with patch.dict(replies, {path: result}), self.assertRaises(RuntimeError):
                    cd.guest_check(self.new)

    def test_guest_policy(self):
        config = """server {
            location ^~ /api/ {
                limit_req zone=aasp_guest burst=15 nodelay;
                limit_req zone=aasp_all_api burst=30 nodelay;
                proxy_pass http://127.0.0.1:8000;
            }
            location / { proxy_pass http://127.0.0.1:8080; }
        }"""
        self.proxy.write_text(config)
        cd.guest_policy()
        for invalid in [config.replace('aasp_guest', 'other'), config.replace('8000', '8001'),
                        config.replace('server {', 'server { auth_basic "Guest";')]:
            self.proxy.write_text(invalid)
            with self.assertRaisesRegex(RuntimeError, '公开访问'):
                cd.guest_policy()

    def test_pause_during_build(self):
        self.run_local_release('pause')

    def test_main_moves_during_build(self):
        self.run_local_release('move')

    def test_direct_push_auto_release_without_approval(self):
        self.run_local_release('release')

    def run_local_release(self, scenario):
        self.active_candidate.return_value = False
        self.new.rmdir()
        self.api.return_value = {'commit': {'sha': self.new.name}, 'protected': False}
        self.git.side_effect = ['', self.new.name, 'a' * 40, '', cd.WORKFLOW, '',
                                'frontend/src/App.vue']
        self.private_json.side_effect = AssertionError('自动发布不应读取批准文件')
        self.activate.side_effect = lambda target: setattr(cd, 'CURRENT', target)
        self.route.side_effect = lambda configs, staged: self.proxy.write_bytes(
            cd.STAGED if staged else cd.PRIMARY)
        with (patch.object(cd, 'eligible', return_value=True), patch('subprocess.check_output', return_value=b''),
              patch.object(cd, 'guest_policy'), patch.object(cd, 'guest_check') as check,
              patch.object(cd, 'wait_candidate'), patch.object(cd, 'build') as build,
              patch('shutil.disk_usage') as usage):
            if scenario == 'pause':
                build.side_effect = lambda *_: (self.root / 'paused').touch()
            elif scenario == 'move':
                build.side_effect = lambda *_: self.api.return_value['commit'].update(sha='c' * 40)
            usage.return_value.free = 10 * 1024**3
            cd.publish()
            build.assert_called_once()
            if scenario != 'release':
                self.assertEqual(cd.CURRENT, self.old)
                self.assertFalse(self.new.exists())
                self.route.assert_not_called()
                self.activate.assert_not_called()
                return
            self.assertEqual(check.call_args_list, [call(self.old), call(self.new), call(self.new)])
        self.assertEqual(cd.CURRENT, self.new)
        self.assertTrue(all(c == call('branches/main') for c in self.api.call_args_list))
        self.assertFalse((self.root / 'pending').exists())
        self.assertEqual(self.proxy.read_bytes(), cd.PRIMARY)
