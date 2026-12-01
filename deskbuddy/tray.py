"""Windows notification-area controls for the Tk desktop app."""

import ctypes
from ctypes import wintypes
from queue import Empty, SimpleQueue
import sys
from threading import Event, Thread

from .paths import asset_root, data_root


class TrayNotReadyError(OSError):
    """Explorer has yet to create the notification area."""


def load_tray_tools():
    tools = data_root() / ".local" / "tray-tools"
    if tools.is_dir() and str(tools) not in sys.path:
        sys.path.append(str(tools))
    from PIL import Image
    from pystray import Menu, MenuItem
    from pystray._util import win32
    from pystray._win32 import Icon

    return Image, Menu, MenuItem, win32, Icon


class WindowsTray:
    def __init__(self):
        Image, Menu, MenuItem, win32, Icon = load_tray_tools()

        class CheckedIcon(Icon):
            def _show(self):
                # pystray 0.19.5's Windows backend discards the shell's return
                # value. Keep the Tk window visible if Windows rejects the icon.
                self._assert_icon_handle()
                data = win32.NOTIFYICONDATAW()
                data.cbSize = ctypes.sizeof(data)
                data.hWnd = self._hwnd
                data.hID = id(self)
                data.uFlags = win32.NIF_MESSAGE | win32.NIF_ICON | win32.NIF_TIP
                data.uCallbackMessage = win32.WM_NOTIFY
                data.hIcon = self._icon_handle
                data.szTip = self.title
                if not win32.Shell_NotifyIcon(win32.NIM_ADD, ctypes.byref(data)):
                    self.stop()
                    raise OSError("Windows rejected the Desk Buddy tray icon")

        find_window = ctypes.windll.user32.FindWindowW
        find_window.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
        find_window.restype = wintypes.HWND
        if not find_window("Shell_TrayWnd", None):
            raise TrayNotReadyError("The Windows notification area is unavailable.")

        with Image.open(asset_root() / "assets" / "pets" / "diogenes" / "symbols" / "idle.png") as asset:
            image = asset.convert("RGBA")
        image.thumbnail((64, 64))
        self.events = SimpleQueue()
        self.ready = Event()
        self.stopping = Event()
        self.icon = CheckedIcon("deskbuddy", image, "Desk Buddy", Menu(
            MenuItem("Open Desk Buddy", lambda: self.events.put("open"), default=True),
            MenuItem("Quit Desk Buddy", lambda: self.events.put("quit")),
        ))
        self.worker = Thread(target=self.run, daemon=True, name="Desk Buddy tray")
        self.worker.start()

    def run(self):
        try:
            self.icon.run(setup=self.show)
        except (OSError, RuntimeError, ValueError):
            pass
        finally:
            self.events.put("closed")

    def show(self, icon):
        # pystray calls setup on its own worker once the Windows loop is ready.
        try:
            if not self.stopping.is_set():
                icon.visible = True
                self.ready.set()
                self.events.put("ready")
                if not self.stopping.is_set():
                    return
        except (OSError, RuntimeError, ValueError):
            pass
        icon.stop()

    def drain(self):
        while True:
            try:
                yield self.events.get_nowait()
            except Empty:
                return

    def close(self):
        self.stopping.set()
        if self.ready.is_set():
            self.icon.stop()
        self.worker.join(timeout=0.5)
