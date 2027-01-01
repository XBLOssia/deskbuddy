"""Experimental local-network output to a paired prism."""
from datetime import datetime
import ipaddress
import json
import math
import re
import socket
import threading
import time
from pathlib import Path

from .connectivity import COMFYUI_OFFLINE, CONNECTION_STATES, SERVICE_OFFLINE, STUDIO_OFFLINE
from .idle_graphs import GRAPH_MAX_BYTES, GRAPH_MODES
from .model import MAX_IDLE_SLEEP_MINUTES, elapsed_time
from .quiet_hours import QuietHours
from .system_load import LOAD_MASK

CODEX_STATES = {"CODEX WORKING", "CODEX READY", "CODEX INTERRUPTED"}
CLAUDE_STATES = {"CLAUDE WORKING", "CLAUDE READY", "CLAUDE INTERRUPTED"}
COMFYUI_STATES = {"COMFYUI WORKING", "COMFYUI QUEUED", COMFYUI_OFFLINE}
NAME_STATES = {"NAME TEST", "NAME ALERT"}
CALENDAR_STATES = {"CALENDAR TEST", "CALENDAR EVENT"}
OUT_WORK_FALLBACK = {"WORKING / USAGE OUT": "CODEX OUT OF USAGE", "WORKING / OUT TEST": "USAGE OUT TEST"}
EXHAUSTED_STATES = {"CODEX OUT OF USAGE", "USAGE OUT TEST"} | OUT_WORK_FALLBACK.keys()
RECOVERY_STATES = {"USAGE RESTORED", "RECOVERY TEST"}
USAGE_MOTION_STATES = EXHAUSTED_STATES | RECOVERY_STATES
LOW_WORK_FALLBACK = {"WORKING / USAGE LOW": "CODEX WORKING", "WORKING / LOW TEST": "WORKING TEST"}
LOW_USAGE_STATES = {"CODEX NEAR LIMIT", "USAGE LOW TEST"} | LOW_WORK_FALLBACK.keys()
USAGE_STATES = USAGE_MOTION_STATES | LOW_USAGE_STATES
STATES = ({"IDLE", "WORKING TEST", "TIMER RUNNING", "INPUT TEST", "INPUT NEEDED", "TIMER DONE", "REPLY TEST"}
          | CODEX_STATES | CLAUDE_STATES | COMFYUI_STATES | NAME_STATES | CALENDAR_STATES | USAGE_STATES | CONNECTION_STATES)
MAX_PENDING_ALERTS = 100  # The prism displays this sentinel as 99+.
MAX_QUEUED_JOBS = 100
LINK_INTERVAL_SECONDS = 5

def display_state(model, attention=None):
    current = (attention or model.attention()).foreground
    if current:
        if current.kind == "reply" and not current.simulated:
            return "CLAUDE READY" if current.key.startswith("claude:") else "CODEX READY"
        if current.kind == "name":
            return "NAME TEST" if current.simulated else "NAME ALERT"
        if current.kind == "input":
            return "INPUT TEST" if current.simulated else "INPUT NEEDED"
        if current.kind == "calendar":
            return "CALENDAR TEST" if current.simulated else "CALENDAR EVENT"
        return {"reply": "REPLY TEST", "timer": "TIMER DONE"}[current.kind]
    working = model.counts()[0]
    if model.waiting_test_approval():
        return "INPUT TEST"
    if model.connection_issue:
        return model.connection_issue.prism_label
    source = model.working_assistant()
    if source == "Claude":
        return "CLAUDE WORKING"
    usage = model.codex_usage
    if usage and usage.level == "exhausted":
        if model.usage_closed_working:
            return "WORKING / OUT TEST" if usage.simulated else "WORKING / USAGE OUT"
        return usage.prism_label
    if model.usage_recovering:
        return "RECOVERY TEST" if usage and usage.simulated else "USAGE RESTORED"
    live_working = source == "Codex"
    if usage and usage.level == "near" and (working or model.timer.running):
        simulated = usage.simulated or (working and not live_working)
        return "WORKING / LOW TEST" if simulated else "WORKING / USAGE LOW"
    if live_working:
        return "CODEX WORKING"
    if working:
        return "WORKING TEST"
    if not model.timer.running and model.comfyui_work:
        return "COMFYUI WORKING" if model.comfyui.running else "COMFYUI QUEUED"
    interrupted = model.interrupted_assistant()
    if not model.timer.running and interrupted:
        return f"{interrupted.upper()} INTERRUPTED"
    if usage and usage.level == "near":
        return usage.prism_label
    return "TIMER RUNNING" if model.timer.running else "IDLE"

def display_snapshot(model, started, attention=None, now=None, *, timer_value=None):
    now = model.clock() if now is None else now
    attention = attention or model.attention(now)
    state = display_state(model, attention)
    pending = min(len(attention.pending), MAX_PENDING_ALERTS)
    parked = min(len(attention.parked), MAX_PENDING_ALERTS)
    timer = model.timer
    if not started:
        return (state, 'N', 0, 0, pending, parked)
    reading = model.timer_reading() if timer_value is None else timer_value
    seconds = min(3_599_999, max(0, math.ceil(reading)))
    # Match the displayed whole second and avoid sending five updates per second.
    fraction = max(0, min(1000, round(1000 * seconds / timer.duration)))
    phase = 'F' if timer.finished else ('R' if timer.running else 'P') + timer.mode[0].upper()
    return (state, phase, seconds, fraction, pending, parked)


def countdown_snapshot(model):
    timer = model.timer
    if model.countdown_run and timer.running and timer.mode == "down":
        duration = max(1, math.ceil(timer.duration * 1000))
        return model.countdown_run, timer.anchor + timer.value, duration
    return None


def load_pairing(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        ipaddress.ip_address(data["host"])
        if not re.fullmatch(r"[0-9a-f]{32}", data["key"]):
            raise ValueError("invalid key")
        return data["host"], data["key"]
    except (OSError, ValueError, TypeError, KeyError):
        return None

class PrismLink:
    def __init__(self, host, key):
        self.host, self.key = host, key
        self.snapshot = ("IDLE", "N", 0, 0, 0, 0)
        self.countdown = None
        self.countdown_supported = None
        self.load_flags = 0
        self.load_supported = None
        self.queued_jobs = 0
        self.service_flags = 0
        self.service_supported = None
        self.comfyui_supported = None
        self.armed_countdown = None
        self.finished_countdown = None
        # None retains compatibility with firmware that only understands V2.
        # A separate manual marker is sent after an explicit schedule disable.
        self.schedule = None
        self.display_mode = None
        self.symbol_style = None
        self.symbols_supported = None
        self.robot_supported = None
        self.alert_pulses = False
        self.effects = ("default", "default")
        self.alternate_brief = False
        self.flash_supported = None
        self.quiet_hours = QuietHours()
        self.usage_animation = False
        self.status_loop_supported = None
        self.idle_sleep_minutes = 0
        self.idle_sleep_supported = None
        self.clock_config = None
        self.clock_supported = None
        self.clock_modes_supported = None
        self.clock_hold_supported = None
        self.clock_installed = None
        self.clock_status = ""
        self.graph_config = [None, None]
        self.graph_installed = [None, None]
        self.graph_supported = [None, None]
        self.graph_status = ["", ""]
        self.next_clock_sync = 0.0
        self.name_label_supported = None
        self.input_label_supported = None
        self.calendar_label_supported = None
        self.usage_label_supported = None
        self.claude_label_supported = None
        self.low_usage_supported = None
        self.usage_recovery_supported = None
        self.connection_supported = None
        self.lock = threading.Lock()
        self.status = "Connecting"
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def set_snapshot(self, snapshot, *, countdown=None, load_flags=0, queued_jobs=0,
                     effects=("default", "default"), alternate_brief=False, service_flags=0):
        if type(service_flags) is not int or not 0 <= service_flags < 48:
            return
        if snapshot[0] not in STATES or type(load_flags) is not int or not 0 <= load_flags <= LOAD_MASK:
            return
        if type(queued_jobs) is not int or not 0 <= queued_jobs <= MAX_QUEUED_JOBS:
            return
        snapshot = tuple(snapshot)
        if len(snapshot) in (4, 5):
            snapshot += (0,) * (6 - len(snapshot))
        with self.lock:
            changed = (snapshot != self.snapshot or countdown != self.countdown or
                       load_flags != self.load_flags or queued_jobs != self.queued_jobs or effects != self.effects
                       or alternate_brief != self.alternate_brief or service_flags != self.service_flags)
            if changed:
                self.effects = effects
                self.alternate_brief = alternate_brief
                self.snapshot = snapshot
                self.countdown = countdown
                self.load_flags = load_flags
                self.queued_jobs = queued_jobs
                self.service_flags = service_flags
        if changed:
            self.wake.set()

    def take_finished_countdown(self):
        with self.lock:
            run, self.finished_countdown = self.finished_countdown, None
        return run

    def countdown_status(self):
        with self.lock:
            if self.countdown is not None:
                if self.countdown_supported is False:
                    return "Offline countdowns require newer prism firmware."
                if self.armed_countdown == self.countdown[0]:
                    return "Countdown armed on prism."
                return "Waiting for the prism to confirm the countdown."
            if self.armed_countdown and self.snapshot[1] not in ("RD", "F") and self.countdown_supported is not False:
                return "Waiting for the prism to clear its countdown."
        return ""

    def set_schedule(self, level, slot, *, force_clear=False):
        """Queue scheduled output or explicitly restore manual brightness.

        Calls are non-blocking; the worker retries the latest value, including
        explicit disable, on each heartbeat and after reconnecting.
        """
        if level is None and slot is None:
            with self.lock:
                desired = ('M', 'manual') if force_clear or self.schedule is not None else None
                changed = desired != self.schedule
                self.schedule = desired
        else:
            if type(level) is not int or not 0 <= level <= 100:
                raise ValueError('Scheduled brightness must be an integer from 0 to 100.')
            if not isinstance(slot, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,32}', slot, flags=re.ASCII):
                raise ValueError('Invalid brightness schedule slot.')
            desired = (level, slot)
            with self.lock:
                changed = desired != self.schedule
                self.schedule = desired
        if changed:
            self.wake.set()

    def set_display_mode(self, mode):
        """Select a prism view; unconfigured clients remain on V2/V3."""
        if mode not in ('character', 'symbol'):
            raise ValueError('Unknown prism display mode.')
        with self.lock:
            changed = self.display_mode != mode
            self.display_mode = mode
        if changed:
            self.wake.set()

    def set_symbol_style(self, pack, legend):
        if pack not in ("diogenes", "robot") or legend not in ("cardinal", "even", "dive", "none"):
            raise ValueError("Unknown symbol pack or dial markings.")
        style = pack, ("cardinal", "even", "dive", "none").index(legend)
        with self.lock:
            changed = self.symbol_style != style
            self.symbol_style = style
        if changed:
            self.wake.set()

    def set_alert_pulses(self, enabled, quiet_hours=QuietHours()):
        with self.lock:
            changed = self.alert_pulses != enabled or self.quiet_hours != quiet_hours
            self.alert_pulses = enabled
            self.quiet_hours = quiet_hours
        if changed:
            self.wake.set()

    def set_usage_animation(self, enabled):
        with self.lock:
            changed = self.usage_animation != enabled
            self.usage_animation = enabled
        if changed:
            self.wake.set()

    def set_idle_sleep(self, minutes):
        if type(minutes) is not int or not 0 <= minutes <= MAX_IDLE_SLEEP_MINUTES:
            raise ValueError("Invalid prism idle sleep timeout.")
        with self.lock:
            changed = self.idle_sleep_minutes != minutes
            self.idle_sleep_minutes = minutes
        if changed:
            self.wake.set()

    def set_idle_clock(self, minutes=0, payload=None, *, placement="idle", transparent=False):
        if (type(minutes) is not int or not 0 <= minutes <= MAX_IDLE_SLEEP_MINUTES or
                (payload is None and minutes != 0)):
            raise ValueError("Invalid prism clock settings.")
        mode = {"idle": 0, "main": 1, "overlay": 3 if transparent else 2}[placement]
        with self.lock:
            old, self.clock_config = self.clock_config, (minutes, payload, mode)
        if old != self.clock_config:
            self.wake.set()

    def set_idle_graph(self, minutes=0, mode="", payload=None, *, main=False):
        valid_delay = minutes == 0 if main else 1 <= minutes <= MAX_IDLE_SLEEP_MINUTES
        if mode and (mode not in GRAPH_MODES or not valid_delay
                     or not payload or len(payload) > GRAPH_MAX_BYTES):
            raise ValueError("Invalid prism graph settings.")
        config = (minutes, GRAPH_MODES[mode], payload) if mode else (0, 0, None)
        with self.lock:
            old, self.graph_config[main] = self.graph_config[main], config
        if old != config:
            self.wake.set()

    def sync_idle_graph(self, config, *, main=False):
        if config is None or config == self.graph_installed[main]:
            return
        minutes, mode, payload = config
        command = f"{self.key}\tGRAPH" + (" MAIN " if main else " ")
        try:
            if self.graph_supported[main] is None:
                response = self.exchange(f"{command}CAPS\n")
                if response not in (b"OK GRAPH", b"ERR"):
                    raise OSError("Unexpected prism graph capability response.")
                self.graph_supported[main] = response == b"OK GRAPH"
            if not self.graph_supported[main]:
                feature = "Default graphs" if main else "Idle graphs"
                self.graph_status[main] = f"{feature} require newer prism firmware." if mode else ""
                return
            if mode:
                header = f"{command}{len(payload)}\t{minutes}\t{mode}\n".encode("ascii")
                response = self.exchange(header + payload)
            else:
                response = self.exchange(f"{command}OFF\n")
            if response != b"OK GRAPH":
                raise OSError("The prism did not accept the idle graph.")
            self.graph_installed[main] = config
            self.graph_status[main] = ""
        except OSError:
            self.graph_installed[main] = None
            self.graph_status[main] = "Waiting to sync prism graph…" if mode else ""

    def sync_idle_clock(self, config):
        if config is None:
            return
        minutes, payload, mode = config
        try:
            if self.clock_supported is None:
                caps = self.exchange(f"{self.key}\tCLOCK CAPS\n")
                if caps not in (b"OK CLOCK", b"ERR"):
                    raise OSError("Unexpected clock capability response.")
                self.clock_supported = caps == b"OK CLOCK"
            if not self.clock_supported:
                self.clock_status = "Idle clock requires newer prism firmware." if payload else ""
                return
            if mode and self.clock_modes_supported is None:
                response = self.exchange(f"{self.key}\tCLOCK MODES\n")
                if response not in (b"OK MODES", b"ERR"):
                    raise OSError("Unexpected clock placement response.")
                self.clock_modes_supported = response == b"OK MODES"
            unsupported = mode and not self.clock_modes_supported
            if payload is None:
                if self.clock_installed != config and self.exchange(f"{self.key}\tCLOCK OFF\n") != b"OK CLOCK":
                    raise OSError("Could not turn off the prism clock.")
                self.clock_installed = config
                self.clock_status = ""
                return
            if minutes == 0 and self.clock_hold_supported is None:
                response = self.exchange(f"{self.key}\tCLOCK HOLD\n")
                if response not in (b"OK HOLD", b"ERR"):
                    raise OSError("Unexpected keep-default capability response.")
                self.clock_hold_supported = response == b"OK HOLD"
            hold_unsupported = minutes == 0 and not self.clock_hold_supported
            changed = config != self.clock_installed
            if changed and (self.clock_installed is None or self.clock_installed[1] != payload):
                start = f"{self.key}\tCLOCK DATA\n".encode("ascii")
                if self.exchange(start+payload) != b"OK CLOCK":
                    raise OSError("The prism did not accept the clock artwork.")
            if changed or time.monotonic() >= self.next_clock_sync:
                now = datetime.now().astimezone()
                wall = int(now.timestamp()+now.utcoffset().total_seconds())
                suffix = f"\t{mode}" if mode and not unsupported else ""
                delay = MAX_IDLE_SLEEP_MINUTES if hold_unsupported else minutes
                if self.exchange(f"{self.key}\tCLOCK TIME\t{wall}\t{delay}{suffix}\n") != b"OK CLOCK":
                    raise OSError("The prism needs the clock artwork again.")
                self.next_clock_sync = time.monotonic()+30
            self.clock_installed = config
            self.clock_status = "Clock placement requires newer firmware. Using the idle clock." if unsupported else ""
            if hold_unsupported:
                self.clock_status = "Keeping the default after idle requires newer prism firmware."
        except OSError:
            self.clock_installed = None
            self.clock_status = "Waiting to sync idle clock…" if payload else ""

    def exchange(self, message):
        with socket.create_connection((self.host, 4210), timeout=2) as sock:
            sock.settimeout(2)
            if isinstance(message, bytes):
                sock.settimeout(6)
            else:
                message = message.encode("ascii")
            sock.sendall(message)
            # The prism closes each connection after one newline-terminated
            # response. Read the complete line even if TCP splits it.
            response = b""
            while not response.endswith(b"\n") and len(response) < 16:
                chunk = sock.recv(16 - len(response))
                if not chunk:
                    break
                response += chunk
            if not response.endswith(b"\n"):
                raise OSError("incomplete prism response")
            return response.strip()

    def run(self):
        sent_style = None
        refresh_style = 0.0
        supports_count = None
        supports_codex = None
        supports_badge = None
        supports_sleep = None
        while not self.stop_event.is_set():
            self.wake.clear()
            try:
                if supports_count is None:
                    caps = self.exchange(f"{self.key}\tCAPS\n")
                    if caps not in (b"OK V6", b"ERR"):
                        raise OSError("unexpected prism capability response")
                    supports_count = caps == b"OK V6"
                with self.lock:
                    state, phase, seconds, fraction, pending, parked = self.snapshot
                    schedule = self.schedule
                    display_mode = self.display_mode
                    style = self.symbol_style
                    alert_pulses = self.alert_pulses
                    effect, timer_effect = self.effects
                    alternate_brief = self.alternate_brief
                    quiet_hours = self.quiet_hours
                    motion_enabled = self.usage_animation
                    animate_usage = motion_enabled and state in USAGE_MOTION_STATES
                    idle_minutes = self.idle_sleep_minutes
                    countdown, armed = self.countdown, self.armed_countdown
                    load_flags = self.load_flags
                    queued_jobs = self.queued_jobs
                    service_flags = self.service_flags
                    idle_clock = self.clock_config
                    idle_graph, default_graph = self.graph_config
                if self.flash_supported is None and (effect in ("twice", "repeat") or timer_effect in ("twice", "hold")):
                    cap = self.exchange(f"{self.key}\tCAPS FLASH\n") if supports_count else b"ERR"
                    if cap not in (b"OK FLASH", b"ERR"):
                        raise OSError("Unexpected prism alert capability response.")
                    self.flash_supported = cap == b"OK FLASH"
                quiet = quiet_hours.active_at(time.time())
                flash = not quiet or (state in NAME_STATES and quiet_hours.allow_name_pulses)
                pulses = (alert_pulses if effect == "default" else effect in ("twice", "repeat")) and (
                    state in NAME_STATES and (not quiet or quiet_hours.allow_name_pulses)
                    or state == 'TIMER DONE' and not quiet
                )
                if style and (style != sent_style or time.monotonic() >= refresh_style):
                    pack, legend = style
                    response = self.exchange(f"{self.key}\tSYMBOLS\t{pack}\t{legend}\n")
                    if response not in (b"OK SYMBOLS", b"ERR"):
                        raise OSError("Unexpected prism symbol response.")
                    self.symbols_supported = response == b"OK SYMBOLS"
                    if pack == "robot" and self.symbols_supported and self.robot_supported is not True:
                        self.robot_supported = self.exchange(f"{self.key}\tCAPS ROBOT\n") == b"OK ROBOT"
                    sent_style, refresh_style = style, time.monotonic()+30
                if (service_flags or state == STUDIO_OFFLINE) and self.service_supported is None:
                    cap = self.exchange(f"{self.key}\tCAPS SOURCE\n") if supports_count else b"ERR"
                    if cap not in (b"OK V13", b"ERR"):
                        raise OSError("Unexpected prism service capability response.")
                    self.service_supported = cap == b"OK V13"
                    if self.service_supported:
                        self.comfyui_supported = self.status_loop_supported = self.load_supported = True
                        self.countdown_supported = self.idle_sleep_supported = supports_badge = supports_sleep = True
                if not self.service_supported and state == STUDIO_OFFLINE:
                    state = SERVICE_OFFLINE
                if queued_jobs or state in COMFYUI_STATES:
                    if self.comfyui_supported is None:
                        cap = self.exchange(f"{self.key}\tCAPS COMFY\n") if supports_count else b"ERR"
                        if cap not in (b"OK V12", b"ERR"):
                            raise OSError("unexpected prism ComfyUI capability response")
                        self.comfyui_supported = cap == b"OK V12"
                        if self.comfyui_supported:
                            self.status_loop_supported = self.load_supported = self.countdown_supported = True
                            self.idle_sleep_supported = supports_badge = supports_sleep = True
                    if not self.comfyui_supported and state in COMFYUI_STATES:
                        state = SERVICE_OFFLINE if state == COMFYUI_OFFLINE else "WORKING TEST"
                if motion_enabled and self.status_loop_supported is None:
                    cap = self.exchange(f"{self.key}\tCAPS LOOP\n") if supports_count else b"ERR"
                    if cap not in (b"OK V11", b"ERR"):
                        raise OSError("unexpected prism animation capability response")
                    self.status_loop_supported = cap == b"OK V11"
                    if self.status_loop_supported:
                        self.load_supported = self.countdown_supported = self.idle_sleep_supported = True
                        supports_badge = supports_sleep = True
                if load_flags and self.load_supported is None:
                    cap = self.exchange(f"{self.key}\tCAPS LOAD\n") if supports_count else b"ERR"
                    if cap not in (b"OK V10", b"ERR"):
                        raise OSError("unexpected prism load capability response")
                    self.load_supported = cap == b"OK V10"
                    if self.load_supported:
                        self.countdown_supported = self.idle_sleep_supported = True
                        supports_badge = supports_sleep = True
                if (countdown or armed) and self.countdown_supported is None:
                    cap = self.exchange(f"{self.key}\tCAPS TIMER\n") if supports_count else b"ERR"
                    if cap not in (b"OK V9", b"ERR"):
                        raise OSError("unexpected prism timer capability response")
                    self.countdown_supported = cap == b"OK V9"
                    if self.countdown_supported:
                        supports_badge = supports_sleep = True
                        self.idle_sleep_supported = True
                if idle_minutes and supports_sleep is None:
                    if supports_count:
                        sleep_cap = self.exchange(f"{self.key}\tCAPS SLEEP\n")
                        if sleep_cap not in (b"OK V8", b"ERR"):
                            raise OSError("unexpected prism capability response")
                        supports_sleep = sleep_cap == b"OK V8"
                    else:
                        supports_sleep = False
                    self.idle_sleep_supported = supports_sleep
                    if supports_sleep:
                        supports_badge = True
                if state in CONNECTION_STATES:
                    if self.connection_supported is None:
                        cap = self.exchange(f"{self.key}\tCAPS HEALTH\n") if supports_count else b"ERR"
                        if cap not in (b"OK HEALTH", b"ERR"):
                            raise OSError("unexpected prism connection status response")
                        self.connection_supported = cap == b"OK HEALTH"
                    if not self.connection_supported:
                        state = "TIMER RUNNING" if phase.startswith("R") else "IDLE"
                if state in LOW_USAGE_STATES:
                    if self.low_usage_supported is None:
                        cap = self.exchange(f"{self.key}\tCAPS LOW\n") if supports_count else b"ERR"
                        if cap not in (b"OK LOW", b"ERR"):
                            raise OSError("unexpected prism low-usage response")
                        self.low_usage_supported = cap == b"OK LOW"
                        if self.low_usage_supported:
                            self.usage_label_supported = True
                    if not self.low_usage_supported:
                        state = LOW_WORK_FALLBACK.get(state, state)
                if state in CODEX_STATES:
                    if supports_count and supports_codex is None:
                        labels = self.exchange(f"{self.key}\tCAPS CODEX\n")
                        if labels not in (b"OK CODEX", b"ERR"):
                            raise OSError("unexpected prism capability response")
                        supports_codex = labels == b"OK CODEX"
                    if not supports_codex:
                        state = "TIMER RUNNING" if phase.startswith("R") else "IDLE"
                if state in CLAUDE_STATES:
                    if self.claude_label_supported is None:
                        labels = self.exchange(f"{self.key}\tCAPS CLAUDE\n") if supports_count else b"ERR"
                        if labels not in (b"OK CLAUDE", b"ERR"):
                            raise OSError("Unexpected Claude capability response.")
                        self.claude_label_supported = labels == b"OK CLAUDE"
                    if not self.claude_label_supported:
                        state = "TIMER RUNNING" if phase.startswith("R") else "IDLE"
                if state == "NAME ALERT":
                    if self.name_label_supported is None:
                        labels = self.exchange(f"{self.key}\tCAPS NAME\n") if supports_count else b"ERR"
                        if labels not in (b"OK NAME", b"ERR"):
                            raise OSError("unexpected prism name-alert response")
                        self.name_label_supported = labels == b"OK NAME"
                    if not self.name_label_supported:
                        state = "TIMER RUNNING" if phase.startswith("R") else "IDLE"
                        pulses = False
                if state == "INPUT NEEDED":
                    if self.input_label_supported is None:
                        labels = self.exchange(f"{self.key}\tCAPS INPUT\n") if supports_count else b"ERR"
                        if labels not in (b"OK INPUT", b"ERR"):
                            raise OSError("unexpected prism input-alert response")
                        self.input_label_supported = labels == b"OK INPUT"
                    if not self.input_label_supported:
                        state = "TIMER RUNNING" if phase.startswith("R") else "IDLE"
                if state in CALENDAR_STATES:
                    if self.calendar_label_supported is None:
                        labels = self.exchange(f"{self.key}\tCAPS CALENDAR\n") if supports_count else b"ERR"
                        if labels not in (b"OK CALENDAR", b"ERR"):
                            raise OSError("unexpected prism calendar-alert response")
                        self.calendar_label_supported = labels == b"OK CALENDAR"
                    if not self.calendar_label_supported:
                        state = "TIMER RUNNING" if phase.startswith("R") else "IDLE"
                if state in OUT_WORK_FALLBACK or state in RECOVERY_STATES:
                    if self.usage_recovery_supported is None:
                        cap = self.exchange(f"{self.key}\tCAPS RECOVERY\n") if supports_count else b"ERR"
                        if cap not in (b"OK RECOVERY", b"ERR"):
                            raise OSError("unexpected prism usage recovery response")
                        self.usage_recovery_supported = cap == b"OK RECOVERY"
                        if self.usage_recovery_supported:
                            self.usage_label_supported = True
                    if not self.usage_recovery_supported:
                        if state in RECOVERY_STATES:
                            state = "TIMER RUNNING" if phase.startswith("R") else "IDLE"
                            animate_usage = False
                        else:
                            state = OUT_WORK_FALLBACK[state]
                if state in USAGE_STATES:
                    if self.usage_label_supported is None:
                        labels = self.exchange(f"{self.key}\tCAPS USAGE\n") if supports_count else b"ERR"
                        if labels not in (b"OK USAGE", b"ERR"):
                            raise OSError("unexpected prism usage response")
                        self.usage_label_supported = labels == b"OK USAGE"
                    if not self.usage_label_supported:
                        state = "TIMER RUNNING" if phase.startswith("R") else "IDLE"
                        animate_usage = False
                if parked and supports_count and supports_badge is None:
                    badge_cap = self.exchange(f"{self.key}\tCAPS BADGE\n")
                    if badge_cap not in (b"OK V7", b"ERR"):
                        raise OSError("unexpected prism capability response")
                    supports_badge = badge_cap == b"OK V7"
                if supports_count or pulses or display_mode is not None:
                    level, slot = schedule if schedule is not None else ('N', 'none')
                    mode = display_mode or 'keep'
                    version = ('V13' if self.service_supported else 'V12' if self.comfyui_supported else 'V11' if self.status_loop_supported
                               else 'V10' if self.load_supported else 'V9' if self.countdown_supported
                               else 'V8' if supports_sleep else 'V7' if supports_badge
                               else 'V6' if supports_count else 'V5' if pulses else 'V4')
                    fields = f"{level}\t{slot}\t{mode}"
                    if supports_count:
                        pulse_flag = int(pulses or animate_usage)
                        if self.flash_supported and flash and state in (
                                NAME_STATES | CALENDAR_STATES | {"TIMER DONE", "INPUT NEEDED", "INPUT TEST",
                                                               "CLAUDE READY", "CODEX READY", "REPLY TEST"}):
                            pulse_flag = {"repeat": 2, "twice": 4 if alternate_brief else 3}.get(effect, pulse_flag)
                        fields += f"\t{pulse_flag}\t{pending}"
                    if supports_badge:
                        fields += f"\t{parked}"
                    if supports_sleep:
                        # Preserve the full queue on the wire. Only foreground notices inhibit sleep.
                        fields += f"\t{0 if pending > parked else idle_minutes}"
                    if self.countdown_supported:
                        if countdown:
                            run, deadline, duration = countdown
                            remaining = max(0, min(duration, math.ceil((deadline - elapsed_time()) * 1000)))
                            # The board keeps this choice if it finishes the run offline.
                            quiet_at_end = quiet_hours.active_at(time.time() + remaining / 1000)
                            enabled = alert_pulses if timer_effect == "default" else timer_effect in ("repeat", "twice")
                            timer_flag = int(enabled and not quiet_at_end)
                            if self.flash_supported:
                                if timer_effect == "twice":
                                    timer_flag = 4 if quiet_at_end else 3
                                elif timer_effect == "hold":
                                    timer_flag = 5
                            fields += f"\t{run}\t{remaining}\t{duration}\t{timer_flag}"
                        else:
                            fields += "\t-\t0\t0\t0"
                    if self.load_supported:
                        fields += f"\t{load_flags}"
                    if self.status_loop_supported:
                        fields += f"\t{int(motion_enabled)}"
                    if self.comfyui_supported:
                        fields += f"\t{queued_jobs}"
                    if self.service_supported:
                        fields += f"\t{service_flags}"
                elif schedule is None:
                    version, fields = 'V2', ''
                else:
                    version, fields = 'V3', f"{schedule[0]}\t{schedule[1]}"
                message = f"{self.key}\t{version}\t{state}\t{phase}\t{seconds}\t{fraction}"
                if fields:
                    message += f"\t{fields}"
                response = self.exchange(message + "\n")
                completed = self.countdown_supported and countdown is not None and response == b"OK DONE"
                if response != b"OK" and not completed:
                    raise OSError("prism rejected message")
                if self.countdown_supported:
                    with self.lock:
                        self.armed_countdown = countdown[0] if countdown else None
                        if completed:
                            self.finished_countdown = countdown[0]
                self.status = "Connected"
                if default_graph and default_graph[1]:
                    self.sync_idle_graph(default_graph, main=True)
                self.sync_idle_clock(idle_clock)
                self.sync_idle_graph(idle_graph)
                if default_graph and not default_graph[1]:
                    self.sync_idle_graph(default_graph, main=True)
            except OSError:
                sent_style = None
                self.service_supported = None
                self.flash_supported = None
                self.symbols_supported = None
                self.robot_supported = None
                supports_count = None
                supports_codex = None
                supports_badge = None
                supports_sleep = None
                self.idle_sleep_supported = None
                self.clock_supported = None
                self.clock_modes_supported = None
                self.clock_hold_supported = None
                self.clock_installed = None
                self.graph_installed = [None, None]
                self.graph_supported = [None, None]
                self.countdown_supported = None
                self.load_supported = None
                self.comfyui_supported = None
                self.status_loop_supported = None
                self.name_label_supported = None
                self.input_label_supported = None
                self.calendar_label_supported = None
                self.usage_label_supported = None
                self.claude_label_supported = None
                self.low_usage_supported = None
                self.usage_recovery_supported = None
                self.connection_supported = None
                self.status = "Disconnected; retrying"
                # Keep the newest snapshot, but do not let updates interrupt
                # the retry interval while the device is unreachable.
                self.stop_event.wait(LINK_INTERVAL_SECONDS)
                continue
            self.wake.wait(LINK_INTERVAL_SECONDS)

    def close(self):
        self.stop_event.set()
        self.wake.set()
