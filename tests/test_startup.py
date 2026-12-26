from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from deskbuddy import startup
from deskbuddy.instance import desktop_instance


class WindowsStartupTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows notification area")
    def test_one_publisher_per_directory_and_repeat_launch_opens_once(self):
        with TemporaryDirectory() as folder:
            with desktop_instance(folder) as poll:
                with desktop_instance(Path(folder) / "other") as other:
                    self.assertFalse(other())
                with desktop_instance(folder, activate=False) as login:
                    self.assertIsNone(login)
                self.assertFalse(poll())
                with desktop_instance(folder.upper()) as duplicate:
                    self.assertIsNone(duplicate)
                self.assertTrue(poll())
                self.assertFalse(poll())
            with desktop_instance(folder) as reopened:
                self.assertFalse(reopened())

    def test_source_command_uses_windowless_python_and_quotes_paths(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "Desk Buddy Project"
            root.mkdir()
            python = root / "python.exe"
            pythonw = root / "pythonw.exe"
            launcher = root / "Desk Buddy.pyw"
            pythonw.touch()
            launcher.touch()
            with patch.object(startup.sys, "executable", str(python)), patch.object(
                    startup, "asset_root", return_value=root), patch.object(
                    startup, "data_root", return_value=root), patch.object(startup, "MAX_COMMAND_LENGTH", 10_000):
                self.assertEqual(
                    startup.startup_command(root / ".local" / "state.json"),
                    f'"{pythonw}" "{launcher}" --start-in-tray',
                )

    def test_portable_command_preserves_custom_state_path(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            executable = root / "Desk Buddy.exe"
            state = root / "Private settings" / "state.json"
            with patch.object(startup.sys, "executable", str(executable)), patch.object(
                    startup.sys, "frozen", True, create=True), patch.object(
                    startup, "data_root", return_value=root), patch.object(startup, "MAX_COMMAND_LENGTH", 10_000):
                self.assertEqual(
                    startup.startup_command(state),
                    f'"{executable}" --start-in-tray --state "{state.resolve()}"',
                )

    def test_registration_is_opt_in_and_only_removes_its_own_entry(self):
        registry = MagicMock()
        registry.QueryValueEx.side_effect = FileNotFoundError
        with patch.dict(sys.modules, {"winreg": registry}), patch.object(
                startup, "startup_command", return_value="test command") as command:
            self.assertFalse(startup.startup_enabled())
            registry.CreateKeyEx.assert_not_called()
            registry.SetValueEx.assert_not_called()

            startup.set_startup_enabled(True, "state.json")
            command.assert_called_once_with("state.json")
            registry.CreateKeyEx.assert_called_once_with(
                registry.HKEY_CURRENT_USER, startup.RUN_KEY, 0, registry.KEY_SET_VALUE,
            )
            registry.SetValueEx.assert_called_once_with(
                registry.CreateKeyEx.return_value.__enter__.return_value,
                startup.VALUE_NAME, 0, registry.REG_SZ, "test command",
            )
            registry.QueryValueEx.side_effect = None
            self.assertTrue(startup.startup_enabled())

            startup.set_startup_enabled(False, "state.json")
            registry.DeleteValue.assert_called_once_with(
                registry.OpenKey.return_value.__enter__.return_value, startup.VALUE_NAME,
            )
            registry.DeleteValue.side_effect = FileNotFoundError
            startup.set_startup_enabled(False, "state.json")

    def test_command_over_windows_limit_leaves_registration_untouched(self):
        registry = MagicMock()
        with patch.dict(sys.modules, {"winreg": registry}), patch.object(
                startup.sys, "frozen", True, create=True), patch.object(
                startup, "list2cmdline", return_value="x" * 261):
            with self.assertRaisesRegex(ValueError, "launch path is too long"):
                startup.set_startup_enabled(True, "state.json")
        registry.CreateKeyEx.assert_not_called()
