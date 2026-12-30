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

    def test_cached_main(self):
        head = 'b' * 40
        with (patch('subprocess.run', return_value=Mock(returncode=0, stdout=head + '\n')) as read,
              patch('subprocess.check_output') as fetch):
            cd.preflight_read(cd.git, 'sync-main', head)
            self.assertEqual(read.call_args.args[0][-4:],
                             ['rev-parse', '--verify', '--quiet', 'refs/heads/main^{commit}'])
            fetch.assert_not_called()

    def test_missing_or_stale_main(self):
        head = 'b' * 40
        for status, value in ((1, ''), (0, 'a' * 40), (128, head)):
            with (self.subTest(status=status),
                  patch('subprocess.run', return_value=Mock(returncode=status, stdout=value)),
                  patch('subprocess.check_output', return_value='') as fetch):
                cd.preflight_read(cd.git, 'sync-main', head)
                fetch.assert_called_once()
                self.assertEqual(fetch.call_args.args[0][-5:], [
                    'fetch', '--quiet', '--no-tags', f'https://github.com/{cd.REPO}.git',
                    'refs/heads/main:refs/heads/main'])

    def test_retry_rechecks_main(self):
        head = 'b' * 40
        error = subprocess.CalledProcessError(128, 'git', stderr='GnuTLS recv error (-110)')
        with (patch('subprocess.run', side_effect=[Mock(returncode=1), Mock(returncode=0, stdout=head)]),
              patch('subprocess.check_output', side_effect=error) as fetch):
            cd.preflight_read(cd.git, 'sync-main', head)
            fetch.assert_called_once()
            self.sleep.assert_called_once_with(2)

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

    def test_fallback_after_stall_and_disconnect(self):
        stall = subprocess.CalledProcessError(124, cd.FETCH_LIMIT + ['git'])
        reset = subprocess.CalledProcessError(128, 'git', stderr='HTTP/2 stream was reset')
        with (patch('subprocess.run', return_value=Mock(returncode=1)),
              patch('subprocess.check_output', side_effect=[stall, reset, '']) as run):
            cd.preflight_read(cd.git, 'sync-main', 'b' * 40)
        first, second, last = [item.args[0] for item in run.call_args_list]
        self.assertNotIn('http.version=HTTP/1.1', first)
        self.assertIn('http.version=HTTP/1.1', second)
        self.assertNotIn('protocol.version=0', second)
        self.assertIn('protocol.version=0', last)
        for cmd in (first, second, last):
            self.assertIn('http.lowSpeedTime=15', cmd)
            self.assertIn('timeout', cmd)
            self.assertNotIn('http.sslVerify=false', cmd)
            self.assertEqual(cmd[-5:], first[-5:])
        self.assertEqual(self.sleep.call_args_list, [call(2), call(5)])

    def test_next_cycle_recovers(self):
        error = subprocess.CalledProcessError(128, 'git', stderr='Operation too slow')
        with (patch('subprocess.run', return_value=Mock(returncode=1)),
              patch('subprocess.check_output', side_effect=[error, error, error, '']) as run):
            with self.assertRaises(subprocess.CalledProcessError):
                cd.preflight_read(cd.git, 'sync-main', 'a' * 40)
            cd.preflight_read(cd.git, 'sync-main', 'b' * 40)
            self.assertEqual(run.call_count, 4)
            self.assertEqual(run.call_args_list[0], run.call_args_list[-1])

    def test_dns(self):
        self.assertTrue(cd.transient(URLError(cd.socket.gaierror(cd.socket.EAI_AGAIN, '临时失败'))))
        self.assertFalse(cd.transient(URLError(cd.socket.gaierror(cd.socket.EAI_NONAME, '无记录'))))

    def test_http_status(self):
        for status in (401, 403, 404, 408, 429, 502, 503, 504):
            for text in (f'Received HTTP code {status} from proxy after CONNECT',
                         f'The requested URL returned error: {status}', f'RPC failed; HTTP {status}'):
                self.assertEqual(cd.transient(subprocess.CalledProcessError(128, 'git', stderr=text)),
                                 status in (408, 502, 503, 504))

    def test_git_fail_closed(self):
        for message in ('certificate verify failed', 'returned error: 403',
                        'authentication failed', 'returned error: 429', 'permission denied'):
            error = subprocess.CalledProcessError(128, 'git', stderr=message + ' early EOF')
            self.assertFalse(cd.transient(error))
        self.assertFalse(cd.transient(subprocess.CalledProcessError(124, ['other'])))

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
