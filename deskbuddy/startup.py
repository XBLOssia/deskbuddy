"""Per-user Windows sign-in registration."""

from pathlib import Path
from subprocess import list2cmdline
import sys

from .paths import asset_root, data_root


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Desk Buddy Companion"
MAX_COMMAND_LENGTH = 260


def startup_command(state_path):
    executable = Path(sys.executable).absolute()
    if getattr(sys, "frozen", False):
        args = [str(executable)]
    else:
        executable = executable.with_name("pythonw.exe")
        launcher = asset_root() / "Desk Buddy.pyw"
        if not executable.is_file() or not launcher.is_file():
            raise OSError("Could not find the Windows Python launcher for Desk Buddy.")
        args = [str(executable), str(launcher)]
    args.append("--start-in-tray")
    state_path = Path(state_path).resolve()
    if state_path != (data_root() / ".local" / "state.json").resolve():
        args.extend(("--state", str(state_path)))
    command = list2cmdline(args)
    if len(command.encode("utf-16-le")) // 2 > MAX_COMMAND_LENGTH:
        raise ValueError("Windows sign-in could not be enabled because the launch path is too long.")
    return command


def startup_enabled():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, VALUE_NAME)
    except FileNotFoundError:
        return False
    return True


def set_startup_enabled(enabled, state_path):
    import winreg

    if enabled:
        command = startup_command(state_path)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command)
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, VALUE_NAME)
        except FileNotFoundError:
            pass
