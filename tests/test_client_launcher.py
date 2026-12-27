import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from desktop.client import DEFAULT_LAUNCHER, launch_client


class LauncherTests(unittest.TestCase):
    def test_launch_uses_exact_file_and_no_shell(self):
        with tempfile.TemporaryDirectory() as root:
            launcher = Path(root) / 'WDlauncher.exe'
            launcher.touch()
            with patch('desktop.client.subprocess.Popen') as run:
                launch_client(launcher)
            run.assert_called_once_with([str(launcher)], cwd=str(launcher.parent), shell=False)

    def test_rejects_missing_and_unexpected_files(self):
        with tempfile.TemporaryDirectory() as root:
            wrong = Path(root) / 'other.exe'
            wrong.touch()
            with patch('desktop.client.subprocess.Popen') as run:
                with self.assertRaises(FileNotFoundError):
                    launch_client(wrong)
                with self.assertRaises(FileNotFoundError):
                    launch_client(Path(root) / 'WDlauncher.exe')
                run.assert_not_called()

    def test_configured_path_has_expected_launcher_name(self):
        self.assertEqual(DEFAULT_LAUNCHER.name.lower(), 'wdlauncher.exe')


if __name__ == '__main__':
    unittest.main()
