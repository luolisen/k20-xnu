"""Host-only tests of installation routing. No subprocess or device commands run."""
from unittest.mock import patch, call
import unittest
import install_local as installer

PAIR = ['20000101T000001Z', '20000101T000002Z']
SCRIPT = 'p1/scripts/store_manage.py'


@patch.object(installer, 'run')
class InstallRouting(unittest.TestCase):
    def test_default_is_plan(self, run):
        installer.main(PAIR)
        run.assert_called_once_with(SCRIPT, 'plan', *PAIR)

    def test_failed_plan(self, run):
        run.side_effect = RuntimeError('unverified pair')
        with patch('sys.stdin.isatty', return_value=True), self.assertRaises(RuntimeError):
            installer.main([*PAIR, '--install'])
        self.assertEqual(run.call_count, 1)

    def test_cancel(self, run):
        with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value='no'):
            with self.assertRaises(SystemExit):
                installer.main([*PAIR, '--install'])
        self.assertEqual(run.call_count, 3)
        self.assertNotIn(call(SCRIPT, 'install', *PAIR), run.call_args_list)

    def test_explicit_confirmation(self, run):
        with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', return_value='ERASE AND INSTALL '+PAIR[0]):
            installer.main([*PAIR, '--install'])
        self.assertEqual(run.call_args_list[0], call(SCRIPT, 'plan', *PAIR))
        self.assertEqual(run.call_args_list[1], call('tools/raphael_layout.py', '--android'))
        self.assertIn('ram.android_preflight()', run.call_args_list[2].args[1])
        self.assertEqual(run.call_args_list[3], call(SCRIPT, 'install', *PAIR))
        self.assertEqual(run.call_count, 4)


if __name__ == '__main__':
    unittest.main(buffer=True)
