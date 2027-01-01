"""Connectivity reports shared by Desk Buddy's host and service integrations."""

import ctypes
from dataclasses import dataclass
import sys
import threading
from uuid import UUID


NETWORK_OFFLINE = "NO INTERNET"
CODEX_OFFLINE = "CODEX OFFLINE"
COMFYUI_OFFLINE = "COMFYUI OFFLINE"
STUDIO_OFFLINE = "LM STUDIO OFFLINE"
SERVICE_OFFLINE = "SERVICE OFFLINE"
CONNECTION_STATES = frozenset((NETWORK_OFFLINE, CODEX_OFFLINE, COMFYUI_OFFLINE, STUDIO_OFFLINE, SERVICE_OFFLINE))


@dataclass(frozen=True)
class ConnectionIssue:
    service: str | None = None

    @property
    def icon(self):
        return {None: "network", "ComfyUI": "nodes", "LM Studio": "layers"}.get(self.service, "service")

    @property
    def label(self):
        return f"{self.service} unavailable" if self.service else "No internet connection"

    @property
    def prism_label(self):
        if self.service is None:
            return NETWORK_OFFLINE
        return {"Codex": CODEX_OFFLINE, "ComfyUI": COMFYUI_OFFLINE, "LM Studio": STUDIO_OFFLINE}.get(self.service, SERVICE_OFFLINE)


def connection_issue(internet, services):
    """Each enabled service reports True, False, or None for unknown."""
    if internet is False:
        return ConnectionIssue()
    return next((ConnectionIssue(name) for name, reachable in services.items() if reachable is False), None)


def windows_internet():
    """Read Windows' Internet connectivity verdict without sending a probe."""
    ole = ctypes.windll.ole32
    apartment_threaded = 2
    if ole.CoInitializeEx(None, apartment_threaded) < 0:
        return None
    try:
        clsid = (ctypes.c_ubyte * 16).from_buffer_copy(UUID("dcb00c01-570f-4a9b-8d69-199fdba5723b").bytes_le)
        iid = (ctypes.c_ubyte * 16).from_buffer_copy(UUID("dcb00000-570f-4a9b-8d69-199fdba5723b").bytes_le)
        manager = ctypes.c_void_p()
        in_process_server = 1
        if ole.CoCreateInstance(clsid, None, in_process_server, iid, ctypes.byref(manager)) < 0:
            return None
        vtable = ctypes.cast(manager, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        # IUnknown::Release is slot 2. IsConnectedToInternet follows IDispatch
        # and the four network enumeration methods in INetworkListManager.
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
        is_connected = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                          ctypes.POINTER(ctypes.c_short))(vtable[11])
        try:
            connected = ctypes.c_short()
            return bool(connected.value) if is_connected(manager, ctypes.byref(connected)) >= 0 else None
        finally:
            release(manager)
    finally:
        ole.CoUninitialize()


class NetworkMonitor:
    def __init__(self):
        self.internet = None
        self.stop = threading.Event()
        if sys.platform == "win32":
            threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while not self.stop.is_set():
            try:
                self.internet = windows_internet()
            except OSError:
                self.internet = None
            self.stop.wait(4)

    def close(self):
        self.stop.set()
