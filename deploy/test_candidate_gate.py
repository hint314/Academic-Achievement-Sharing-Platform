"""发布门禁只模拟系统命令，不改写主机配置。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch

import publish as cd


class Candidate(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.old, self.new = root / 'old', root / 'new'
        conf = root / 'nginx.conf'
        conf.write_bytes(cd.PRIMARY)
        config = patch.multiple(cd, PROXY_FILES=(conf,), CURRENT=self.old, CONTROL=root)
        config.start()
        self.addCleanup(config.stop)
        for name in ('active_candidate', 'approved', 'private_json', 'guest_check', 'journal', 'api', 'eligible', 'wait_candidate', 'route', 'drain', 'switch', 'probe', 'healthy',
                     'subprocess.run', 'subprocess.check_output'):
            patched = patch('publish.' + name)
            setattr(self, name.split('.')[-1], patched.start())
            self.addCleanup(patched.stop)
        (root / 'approved').touch()
        (root / 'pending').touch()
        self.active_candidate.return_value = False
        self.private_json.return_value = {'expires': cd.time.time() + 120, 'reviewer': 'test',
                                          'from': self.old.name, 'to': self.new.name}
        self.route.side_effect = lambda configs, staged: conf.write_bytes(cd.STAGED if staged else cd.PRIMARY)
        self.check_output.return_value = b''
        self.api.return_value = {'commit': {'sha': self.new.name}}

    def execute(self):
        cd.guarded_switch(self.old, self.new, self.private_json.return_value)

    def test_timeout_blocks_route(self):
        self.wait_candidate.side_effect = RuntimeError('超时')
        with self.assertRaisesRegex(RuntimeError, '超时'):
            self.execute()
        self.route.assert_not_called()
        self.switch.assert_not_called()
        self.run.assert_called_with(['systemctl', 'stop', cd.CANDIDATE], check=True)

    def test_port_conflict(self):
        self.check_output.return_value = b'occupied'
        with self.assertRaisesRegex(RuntimeError, '占用'):
            self.execute()
        self.run.assert_not_called()

    def test_failed_second_probe_restores_route(self):
        self.probe.return_value = False
        with self.assertRaisesRegex(RuntimeError, '复查失败'):
            self.execute()
        self.switch.assert_not_called()
        self.assertEqual([c.args[1] for c in self.route.call_args_list], [True, False])

    def test_failed_recovery_preserves_candidate(self):
        self.switch.side_effect = RuntimeError('回退失败')
        self.healthy.side_effect = [True, False]
        with self.assertRaisesRegex(RuntimeError, '保留候选'):
            self.execute()
        self.assertEqual(self.route.call_count, 1)
        self.assertEqual(self.run.call_count, 1)

    def test_ready(self):
        self.execute()
        self.wait_candidate.assert_called_once_with(self.new)
        self.switch.assert_called_once_with(self.old, self.new)
        self.assertEqual(self.drain.call_args_list, [call(8000), call(18002)])
        self.assertEqual([c.args[1] for c in self.route.call_args_list], [True, False])
        self.run.assert_called_with(['systemctl', 'stop', cd.CANDIDATE], check=True)

    def test_changed_head(self):
        self.api.return_value = {'commit': {'sha': 'different'}}
        with self.assertRaisesRegex(RuntimeError, '现网变化'):
            self.execute()
        self.route.assert_not_called()
        self.switch.assert_not_called()

    def test_replaced_approval(self):
        with self.assertRaisesRegex(RuntimeError, '审批发生变化'):
            cd.guarded_switch(self.old, self.new, {})
        self.run.assert_not_called()

    def test_late_pause(self):
        self.drain.side_effect = lambda port: (cd.CONTROL / 'paused').touch()
        with self.assertRaisesRegex(RuntimeError, '复查失败'):
            self.execute()
        self.switch.assert_not_called()
