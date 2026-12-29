import unittest
from unittest.mock import patch, call
import publish as cd


class Deployment(unittest.TestCase):
    def setUp(self):
        self.run_info = dict(head_sha='abc', head_repository={'full_name': cd.REPO},
                             event='push', head_branch='main',
                             conclusion='success', path='.github/workflows/verify.yml')

    def check(self):
        with patch.object(cd, 'api', side_effect=[{'workflow_runs': [self.run_info]}]):
            return cd.eligible('abc')

    def test_direct_main_push_without_pr(self):
        self.assertTrue(self.check())

    def test_wrong_run(self):
        for field, value in [('head_sha', 'other'), ('event', 'pull_request'),
                             ('conclusion', None), ('conclusion', 'failure'),
                             ('head_branch', 'dev'), ('path', 'other')]:
            with self.subTest(field=field, value=value), patch.dict(self.run_info, {field:value}):
                self.assertFalse(self.check())

    def test_other_repository(self):
        self.run_info['head_repository']['full_name'] = 'other/fork'
        self.assertFalse(self.check())

    def test_latest_run_failed(self):
        failed = dict(self.run_info, conclusion='failure')
        with patch.object(cd, 'api', return_value={'workflow_runs': [failed, self.run_info]}):
            self.assertFalse(cd.eligible('abc'))

    def test_missing_run(self):
        with patch.object(cd, 'api', return_value={'workflow_runs': []}):
            self.assertFalse(cd.eligible('abc'))

    def test_recover(self):
        with patch.object(cd, 'activate', side_effect=[RuntimeError(), None]) as activate:
            with self.assertRaises(RuntimeError):
                cd.switch('old', 'new')
            self.assertEqual(activate.call_args_list, [call('new'), call('old')])

    def test_changed_workflow(self):
        with patch.object(cd, 'git', side_effect=['', 'other']):
            with self.assertRaisesRegex(RuntimeError, 'CI'):
                cd.validate('old', 'new')

    def test_changed_schema(self):
        with patch.object(cd, 'git', side_effect=['', cd.WORKFLOW, 'backend/migrations/x.sql']):
            with self.assertRaisesRegex(RuntimeError, '迁移'):
                cd.validate('old', 'new')

    def test_reject_links(self):
        with cd.tempfile.TemporaryDirectory() as tmp:
            source = cd.Path(tmp) / 'source'
            source.mkdir()
            (source / 'file').symlink_to('/etc/passwd')
            with self.assertRaisesRegex(RuntimeError, '链接'):
                cd.copy_tree(source, cd.Path(tmp) / 'out')

    def test_success(self):
        with patch.object(cd, 'activate') as activate:
            cd.switch('old', 'new')
            activate.assert_called_once_with('new')
