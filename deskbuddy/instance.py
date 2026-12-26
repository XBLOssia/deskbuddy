"""Keep a single Windows desktop publisher per local pairing directory."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import sys


@contextmanager
def desktop_instance(directory, *, activate=True):
    """Yield a poll function for the owner, or None for a repeat launch.

    State files in the same directory share pairings and watcher settings.
    A session-local auto-reset event is both the guard and a request to open
    the existing window. Windows releases it even after a crash.
    """
    if sys.platform != "win32":
        yield lambda: False
        return
    path = os.path.normcase(str(Path(directory).resolve()))
    name = "Local\\DeskBuddy-" + hashlib.sha256(os.fsencode(path)).hexdigest()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateEventW
    create.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    create.restype = wintypes.HANDLE
    kernel.SetEvent.argtypes = kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    handle = create(None, False, False, name)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        if error == 183:  # ERROR_ALREADY_EXISTS
            if activate and not kernel.SetEvent(handle):
                raise ctypes.WinError(ctypes.get_last_error())
            yield None
        else:
            yield lambda: kernel.WaitForSingleObject(handle, 0) == 0
    finally:
        kernel.CloseHandle(handle)
