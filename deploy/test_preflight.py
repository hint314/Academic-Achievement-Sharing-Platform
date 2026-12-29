import subprocess
import unittest
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError, URLError

import publish as cd


class Preflight(unittest.TestCase):
    def setUp(self):
        for name in ('time.sleep', 'release_blocked'):
            mock = patch('publish.' + name, return_value=False)
            setattr(self, name.split('.')[-1], mock.start())
            self.addCleanup(mock.stop)

    def test_recover(self):
        operation = Mock(side_effect=[HTTPError('', 504, '', {}, None),
                                      URLError(ConnectionResetError()), 'ok'])
        self.assertEqual(cd.preflight_read(operation, 'branches/main'), 'ok')
        self.assertEqual(self.sleep.call_args_list, [call(2), call(5)])
        self.assertEqual(operation.call_args_list, [call('branches/main')] * 3)

    def test_fetch(self):
        error = subprocess.CalledProcessError(128, 'git', stderr='fatal: expected flush after ref listing')
        with patch('subprocess.check_output', side_effect=[error, '']) as run:
            cd.preflight_read(cd.git, 'fetch', 'origin')
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.kwargs['stderr'], subprocess.PIPE)

    def test_interrupted_tls_transfer(self):
        error = subprocess.CalledProcessError(128, 'git', stderr='GnuTLS recv error (-110)')
        with (patch('subprocess.check_output', side_effect=[error, '']),
              patch('time.monotonic', side_effect=[0, 92])):
            cd.preflight_read(cd.git, 'fetch', 'origin')
        self.sleep.assert_called_once_with(2)

    def test_permanent(self):
        for exc in (HTTPError('', 403, '', {}, None), HTTPError('', 429, '', {}, None),
                    HTTPError('', 503, '', {'Retry-After': '300'}, None),
                    subprocess.CalledProcessError(128, 'git', stderr='certificate verify failed'),
                    subprocess.TimeoutExpired('git', 240), ValueError(), URLError('certificate')):
            op = Mock(side_effect=exc)
            with self.assertRaises(type(exc)):
                cd.preflight_read(op)
            op.assert_called_once()
        self.sleep.assert_not_called()

    def test_stop(self):
        op = Mock(side_effect=TimeoutError())
        with self.assertRaises(TimeoutError):
            cd.preflight_read(op)
        self.assertEqual(op.call_count, 3)
        self.release_blocked.return_value = True
        with self.assertRaisesRegex(RuntimeError, '暂停'):
            cd.preflight_read(op)
        self.assertEqual(op.call_count, 4)

    def test_budget(self):
        op = Mock(side_effect=TimeoutError())
        with patch('time.monotonic', side_effect=[0, 59]), self.assertRaises(TimeoutError):
            cd.preflight_read(op)
        self.sleep.assert_not_called()
