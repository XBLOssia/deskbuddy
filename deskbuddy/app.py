"""Native desktop companion with optional local integrations."""

import argparse
from collections import Counter
from copy import deepcopy
import ctypes
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import math
import secrets
import hashlib
import hmac
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from zoneinfo import ZoneInfo

from .brightness_schedule import LOCATION_PRESETS, schedule_location, time_zone_choices
from .calendar_window import open_calendar_window
from .carousel import CarouselOptions
from .model import Model, SESSION_LABELS, load_state, save_state
from .idle_clock import ClockArtwork, image_tools, pet_tiles
from .idle_graphs import DEFAULT_DISPLAYS, EMPTY_HISTORY, GRAPH_MODES, PET_MODES, graph_png, graph_preview
from .idle_clock_window import open_idle_clock_window
from .instance import desktop_instance
from .codex_activity import ActivityReceiver, ActivityScope, parse_thread_reference
from .claude_activity import configure_hooks as configure_claude_hooks, receiver as claude_receiver
from .codex_approvals import ApprovalObserver
from .codex_desktop import DesktopActivity, recent_desktop_threads
from .codex_usage import UsageMonitor, UsageProbe, UsageReading, UsageTransition
from .comfyui import DEFAULT_PORT as COMFYUI_DEFAULT_PORT, ComfyUIMonitor
from .lm_studio import DEFAULT_PORT as LM_STUDIO_DEFAULT_PORT, LMStudioMonitor
from .connection_icons import draw_connection_icon
from .connectivity import NetworkMonitor
from .diagnostics import Feed, activity
from .alert_rules import Routing, SOURCES
from .services import BADGES, PETS, PET_SOURCES, MODES, SERVICES, ServiceOptions
from .routing import RoomPlayback
from .routing_window import open_routing_window
from .google_calendar import GoogleCalendarSync
from .name_listener import DEFAULT_MICROPHONE, NAME_MODEL, NameAlertSettings, NameListener, input_devices
from .pet_library import PetLibrary
from .paths import asset_root, data_root
from .schedule_settings import make_schedule, read_schedule, write_schedule
from .prism import CLAUDE_STATES, MAX_QUEUED_JOBS, PrismLink
from .prism_devices import PrismDevices
from .prism_pair_window import open_prism_pair
from .prism_settings_window import open_prism_settings
from .prism_preview import ORDINARY, draw_footer, screen_mode
from .prism_settings import PrismSettings
from .prism_update_window import open_prism_update
from .prism_view import read_view, write_view
from .quiet_hours import QuietHours
from .sprites import STATUS_LOOPS, PetAppearance, PetSpriteSheet, PetStatusFrames, closing_frame, status_frame
from .symbols import draw_symbol, exhausted_frame_ms, recovery_frame_ms
from .system_load import CORE_BUSY, CPU_BUSY, GPU_BUSY, LoadMonitor
from .startup import set_startup_enabled, startup_enabled
from .tray import TrayNotReadyError, WindowsTray, load_tray_tools
from .window_layout import ScrollPane, fit_window, maximize_or_restore


BG = "#101a24"
CARD = "#192733"
EDGE = "#314452"
TEXT = "#f0f3eb"
MUTED = "#b0bec8"
MINT = "#9ce2c0"
REPLY_GREEN = "#50e171"
AMBER = "#ffcb8c"
PINK = "#e5b4e3"
BLUE = "#accfff"
FONT = "Segoe UI"
UI_SCALE = 1.0


@dataclass(frozen=True)
class AlertQueueEntry:
    text: str
    notice_key: str | None = None
    test_session: str | None = None
    in_badge: bool = False
    dismissible: bool = True

    @property
    def identity(self):
        return self.notice_key, self.test_session


def px(value):
    return round(value * UI_SCALE)


def scale_layout(widget):
    """Tk fonts use DPI-aware points; scale geometry's pixel units to match."""
    options = widget.keys()
    for name in ("padx", "pady", "borderwidth", "highlightthickness", "wraplength", "insertwidth"):
        if name in options:
            value = float(widget.cget(name) or 0)
            if value:
                widget.configure(**{name: px(value)})
    manager = widget.winfo_manager()
    if manager in ("pack", "grid"):
        info = widget.pack_info() if manager == "pack" else widget.grid_info()
        for name in ("padx", "pady", "ipadx", "ipady"):
            if name in info:
                value = info[name]
                values = (value,) if isinstance(value, (int, float)) else widget.tk.splitlist(value)
                scaled = tuple(px(float(v)) for v in values)
                if scaled:
                    if manager == "pack":
                        widget.pack_configure(**{name: scaled if name in ("padx", "pady") else scaled[0]})
                    else:
                        widget.grid_configure(**{name: scaled if name in ("padx", "pady") else scaled[0]})
    for child in widget.winfo_children():
        scale_layout(child)


def clock_text(seconds):
    seconds = max(0, math.ceil(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours:d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


def label(parent, text="", size=11, color=TEXT, bold=False, **kwargs):
    return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=color,
                    font=(FONT, size, "bold" if bold else "normal"), **kwargs)


def button(parent, text, command, primary=False, **kwargs):
    options = {"padx": 13, "pady": 6}
    options.update(kwargs)
    return tk.Button(parent, text=text, command=command,
                     bg=MINT if primary else EDGE, fg=BG if primary else TEXT,
                     activebackground="#c4f3dc" if primary else "#435c6e",
                     activeforeground=BG if primary else TEXT, relief="flat", bd=0,
                     font=(FONT, 10, "bold"), cursor="hand2", takefocus=True,
                     highlightthickness=2, highlightbackground=parent.cget("bg"),
                     highlightcolor=TEXT, disabledforeground="#7a8994", **options)


class LocalWatcherDialog(simpledialog.Dialog):
    """Display the saved on/off state separately from the suggested port."""

    def __init__(self, parent, name, port, default):
        self.name, self.default = name, default
        self.enabled = tk.BooleanVar(parent, value=bool(port))
        self.port = tk.StringVar(parent, value=str(port or default))
        super().__init__(parent, f"{name} watcher")

    def body(self, master):
        toggle = ttk.Checkbutton(master, text=f"Watch {self.name} on this PC",
                                 variable=self.enabled, command=self.update_port)
        toggle.grid(row=0, column=0, columnspan=2, sticky="w", pady=6)
        ttk.Label(master, text="Local port").grid(row=1, column=0, sticky="w")
        self.entry = ttk.Entry(master, textvariable=self.port, width=10)
        self.entry.grid(row=1, column=1, sticky="e")
        ttk.Label(master, text=f"Default {self.default} · Enter 0 to turn off").grid(
            row=2, column=0, columnspan=2, pady=6)
        self.update_port()
        return self.entry if self.enabled.get() else toggle

    def update_port(self):
        self.entry.configure(state="normal" if self.enabled.get() else "disabled")

    def validate(self):
        value = self.port.get().strip() if self.enabled.get() else "0"
        if not value.isdecimal() or len(value) > 5 or int(value) > 65535:
            messagebox.showerror("Invalid port", "Enter a port from 0 to 65535.", parent=self)
            return False
        self.result = int(value)
        return True


class Buddy(tk.Canvas):
    """Original vector artwork at the target prism's 240-by-240 resolution."""

    def __init__(self, parent, pet=None, *, prism=False):
        super().__init__(parent, width=px(240), height=px(240), bg="black" if prism else "#0e2027", bd=0,
                         highlightthickness=1, highlightbackground=EDGE, takefocus=False)
        self.pet = pet
        self.symbol_pack = "robot" if pet is None else "diogenes"
        self.symbol_view = False
        self.animation_key = None
        self.animation_start = 0
        self.usage_in_motion = False
        self.prism = prism
        self.size = 240

    def resize(self, size):
        if size != self.size:
            self.size = size
            self.configure(width=px(size), height=px(size))

    def unit(self, value):
        return px(value * self.size / 240)

    def draw_prism(self, snapshot, mood, animate, artwork, mode, clock, queued, load, *, offline=False, badges=0):
        if mode in ("status", "overlay"):
            self.draw(mood, animate, **artwork)
        else:
            self.delete("all")
            self.usage_in_motion = False
        if mode == "blank":
            return
        if mode in ("main", "clock", "overlay"):
            from PIL import ImageTk
            now = datetime.now()
            if mode == "overlay":
                tile = clock.overlay_tile(now)
                x, y = (0, 0) if clock.analog else (15, 33 if queued or badges else 18)
            else:
                tile = clock.preview(now, motion=animate, offline=offline)
                x = y = 0
            size = self.unit(tile.width), self.unit(tile.height)
            if size != tile.size:
                tile = tile.resize(size, image_tools()[0].Resampling.NEAREST)
            self.clock_photo = ImageTk.PhotoImage(tile, master=self)
            self.create_image(self.unit(x), self.unit(y), anchor="nw", image=self.clock_photo, tags="prism_clock")
        self.draw_reply_badge(snapshot[5])
        if mode != "clock":
            self.draw_queued_jobs(queued)
            self.draw_load_badges(load)
            draw_footer(self, snapshot, mode, offline=offline)

    def draw_reply_badge(self, count, x=212):
        if not count:
            return
        # Keep the original click target around the smaller envelope.
        self.create_rectangle(self.unit(x-10), self.unit(4), self.unit(x+24), self.unit(38),
                              fill="", outline="", tags="finished_replies")
        self.create_rectangle(self.unit(x), self.unit(6), self.unit(x+23), self.unit(23),
                              fill=REPLY_GREEN, outline="#10251a", width=self.unit(2), tags="finished_replies")
        self.create_line(*(self.unit(v) for v in (x+2, 9, x+12, 16, x+21, 9)),
                         fill="#10251a", width=max(1, self.unit(2)), tags="finished_replies")

    def draw_queued_jobs(self, count):
        if not count:
            return
        count_label = str(count) if count < 100 else "99+"
        color = "#00ffff" if self.prism else BLUE
        self.create_rectangle(self.unit(4), self.unit(4), self.unit(59), self.unit(30), fill="black", outline=color)
        self.create_text(self.unit(31), self.unit(17), text=f"Q {count_label}",
                         font=(FONT, max(7, round(10 * self.size / 240)), "bold"), fill=color)

    def draw_service_badge(self, mask, queued=0):
        if not mask:
            return
        text = next(label for bit, label in BADGES.values() if mask & bit)
        if mask & (mask-1):
            text += "+"
        x = 63 if queued else 4
        self.create_rectangle(self.unit(x), self.unit(4), self.unit(x+43), self.unit(28),
                              fill="#492e1d", outline="", tags="service_badge")
        self.create_text(self.unit(x+21), self.unit(16), text=text, fill=AMBER,
                         font=(FONT, -max(7, self.unit(15)), "bold"), tags="service_badge")

    def draw_load_badges(self, flags):
        cpu = "CPU" if flags & CPU_BUSY else "CPU 1" if flags & CORE_BUSY else ""
        for left, text in ((4, cpu), (186, "GPU" if flags & GPU_BUSY else "")):
            if not text:
                continue
            tags = ("load_badge", "cpu_load" if left == 4 else "gpu_load")
            y = 185 if self.prism else 214
            self.create_rectangle(self.unit(left + 3), self.unit(y), self.unit(left + 47), self.unit(y+21),
                                  fill=BG, outline=AMBER, width=px(2), tags=tags)
            for pin in (y+6, y+13):
                self.create_line(self.unit(left), self.unit(pin), self.unit(left + 50), self.unit(pin),
                                 fill=AMBER, tags=tags)
            self.create_rectangle(self.unit(left + 5), self.unit(y+2), self.unit(left + 45), self.unit(y+19),
                                  fill=BG, outline=BG, tags=tags)
            self.create_text(self.unit(left + 25), self.unit(y+10), text=text,
                             font=(FONT, max(7, round(9 * self.size / 240)), "bold"), fill=AMBER, tags=tags)

    def draw(self, mood, animate=False, *, low_usage=False, closed_working=False, connection=None):
        self.delete("all")
        usage_scene = mood in ("exhausted", "recovery")
        recovering = mood == "recovery"
        self.usage_in_motion = False
        look = f"low_{mood}" if low_usage and mood in ("idle", "working") else mood
        animation_key = (look, animate, self.symbol_view, self.pet)
        now = time.monotonic()
        if self.animation_key != animation_key:
            self.animation_start = now
            self.animation_key = animation_key
        if connection:
            draw_connection_icon(self, connection.icon, self.unit(208 if self.prism else 240),
                                 offset_x=self.unit(16) if self.prism else 0)
            return
        elapsed = now - self.animation_start
        tick = int(elapsed * 6)
        loop_frame = status_frame(mood, elapsed, symbol=self.symbol_view) if animate and mood in STATUS_LOOPS else 0
        if usage_scene:
            look = "exhausted" if recovering else ("exhausted_working" if closed_working else "exhausted_idle")
        if self.symbol_view:
            frame = loop_frame
            if usage_scene:
                frame_ms = exhausted_frame_ms()
                if recovering:
                    frame_ms = recovery_frame_ms(frame_ms)
                frame = closing_frame(elapsed, len(frame_ms) + 1, frame_ms) if animate else len(frame_ms)
                self.usage_in_motion = animate and frame < len(frame_ms)
                if recovering:
                    frame = len(frame_ms) - frame
            draw_symbol(self, look, size=px(self.size), frame=frame,
                        pack=self.symbol_pack)
            return
        dx, dy = STATUS_LOOPS[mood][2:] if loop_frame else (0, 0)
        sign_step = closing_frame(elapsed, 6) if animate else 5
        if self.pet is not None:
            if usage_scene and isinstance(self.pet, PetAppearance) and look not in self.pet.skins:
                look = "exhausted"
            custom_skin = isinstance(self.pet, PetAppearance) and look in self.pet.skins
            needs_sign = mood == "exhausted" and not custom_skin
            frames = self.pet.frames(look if custom_skin else ("idle" if usage_scene else mood),
                                     self.unit(208 if self.prism else 216))
            bundled = isinstance(self.pet, PetAppearance) and self.pet.base.path == (
                asset_root() / "assets" / "pets" / "diogenes" / "spritesheet.png")
            if usage_scene and custom_skin:
                frame_ms = self.pet.exhausted_frame_ms
                if recovering:
                    frame_ms = recovery_frame_ms(frame_ms)
                frame = closing_frame(elapsed, len(frames), frame_ms) if animate else len(frames) - 1
                self.usage_in_motion = animate and frame < len(frames) - 1
                if recovering:
                    frame = len(frames) - 1 - frame
            elif needs_sign:
                frame = 0
                self.usage_in_motion = animate and sign_step < 5
            elif bundled:
                # The idle sheet already has a second expression. The painted
                # roles retain their approved pot and lean into the next pose.
                frame = loop_frame if mood == "idle" and len(frames) > 1 else 0
            else:
                frame = tick % len(frames) if animate else 0
            center_y = 104 if self.prism else 120
            self.create_image(self.unit(120 + dx if bundled else 120), self.unit(center_y + dy if bundled else center_y), image=frames[frame])
            # Status decoration belongs to this app, not to the pet's skin/face.
            tint = {"idle": MINT, "working": BLUE, "attention": AMBER,
                    "name": PINK, "done": MINT, "exhausted": AMBER, "recovery": MINT}[mood]
            if not self.prism:
                self.create_rectangle(self.unit(3), self.unit(3), self.unit(237), self.unit(237), outline=tint, width=px(2))
            if needs_sign:
                self.draw_closed_sign(sign_step)
            return
        offset = dy
        tint = {"idle": MINT, "working": BLUE, "attention": AMBER,
                "name": PINK, "done": MINT, "exhausted": AMBER, "recovery": MINT}[mood]
        if low_usage and mood in ("idle", "working"):
            tint = "#ff5e5e"
        self.create_oval(36, 33, 204, 201, outline="#264249", width=1)
        self.create_oval(61, 190, 179, 204, fill="#09151c", outline="")
        self.create_line(79, 160 + offset, 67, 185 + offset, fill=tint, width=10, capstyle="round")
        self.create_line(161, 160 + offset, 173, 185 + offset, fill=tint, width=10, capstyle="round")
        self.create_polygon(78, 68 + offset, 161, 68 + offset, 181, 89 + offset,
                            181, 158 + offset, 159, 179 + offset, 80, 179 + offset,
                            59, 158 + offset, 59, 90 + offset,
                            smooth=True, splinesteps=24, fill=tint, outline="")
        self.create_line(120, 69 + offset, 120, 48 + offset, fill=tint, width=5)
        self.create_oval(113, 36 + offset, 127, 50 + offset, fill=tint, outline="")
        self.create_polygon(87, 91 + offset, 153, 91 + offset, 163, 103 + offset,
                            163, 142 + offset, 152, 153 + offset, 87, 153 + offset,
                            77, 142 + offset, 77, 103 + offset,
                            smooth=True, splinesteps=16, fill=BG, outline="")
        if mood == "done":
            for x in (99, 141):
                self.create_line(x - 7, 119 + offset, x, 114 + offset, x + 7,
                                 119 + offset, fill=tint, width=3, smooth=True)
        else:
            for x in (100, 140):
                self.create_oval(x - 4, 111 + offset, x + 4, 124 + offset, fill=tint, outline="")
        if mood in ("attention", "name"):
            self.create_oval(116, 135 + offset, 124, 143 + offset, outline=tint, width=2)
        else:
            self.create_arc(107, 125 + offset, 133, 141 + offset, start=190, extent=160,
                            style="arc", outline=tint, width=2)
        if mood in ("attention", "name", "working"):
            self.create_oval(175, 31, 220, 76, fill=tint, outline="")
            symbol = {"attention": "!", "name": "?", "working": "···"}[mood]
            self.create_text(197, 53, text=symbol, fill=BG, font=(FONT, 21, "bold"))
        if not self.prism:
            self.create_text(120, 223, text="DESK BUDDY", fill="#7eaca9", font=(FONT, 8, "bold"))
        scale = px(self.size) / 240
        self.scale("all", 0, 0, scale, scale)
        # Canvas coordinates scale, but line widths are separate pixel values.
        if scale != 1:
            for item in self.find_all():
                if "width" in self.itemconfigure(item) and self.type(item) != "text":
                    self.itemconfigure(item, width=max(1, round(scale * float(self.itemcget(item, "width")))))
        if usage_scene:
            timing = exhausted_frame_ms()
            if recovering:
                timing = recovery_frame_ms(timing)
            frame = closing_frame(elapsed, len(timing) + 1, timing) if animate else len(timing)
            self.usage_in_motion = frame < len(timing)
            if recovering:
                frame = len(timing) - frame
            if not recovering or frame:
                self.draw_closed_sign(frame * 5 // len(timing))

    def draw_closed_sign(self, step):
        y = 48 + min(step, 5) * 18
        self.create_rectangle(self.unit(66), self.unit(y), self.unit(174), self.unit(y + 30),
                              fill=BG, outline=AMBER, width=px(2))
        self.create_text(self.unit(120), self.unit(y + 15), fill=AMBER, text="CLOSED",
                         font=(FONT, max(8, round(13 * self.size / 240)), "bold"))


@dataclass
class PreviewTile:
    frame: tk.Frame
    heading: tk.Button
    connection: tk.Label
    layout: tk.Label
    detail: tk.Label


class App:
    def __init__(self, root, state_path, pet_sheet=None, pet_config=None, *, activation=None):
        global UI_SCALE
        UI_SCALE = max(1.0, round(root.winfo_fpixels("1i") / 96 * 4) / 4)
        self.root, self.state_path = root, Path(state_path)
        self.activation = activation
        self.message = "Changes to the timer are saved on this PC."
        bundled = asset_root() / "assets" / "pets" / "diogenes" / "appearance.json"
        self.prism_pet = PetAppearance(root, bundled)
        self.prism_pet.skins["idle"] = PetStatusFrames(root, bundled.parent / "skins/default.png")
        self.library = PetLibrary(root, self.state_path.parent / "pets", bundled)
        self.selected_pet = None
        if pet_config or pet_sheet or pet_config is False:
            self.pet = (PetAppearance(root, pet_config) if pet_config else
                        PetSpriteSheet(root, pet_sheet) if pet_sheet else None)
        else:
            try:
                self.selected_pet = self.library.selected()
                self.pet = self.library.load(self.selected_pet)
            except (ValueError, OSError, TypeError, KeyError) as exc:
                self.selected_pet = "robot"
                self.pet = None
                self.message = f"Could not load saved pet; using robot. {exc}"
        self.storage_ok = True
        try:
            self.model = load_state(self.state_path)
        except (ValueError, OSError, TypeError, KeyError) as exc:
            self.model = Model()
            # Leave an unreadable state untouched rather than overwriting it.
            self.storage_ok = False
            self.message = f"Saved state could not load; original retained. This run is not saved. ({exc})"
        self.compact = None
        self.tray = None
        self.queue_window = None
        self.foreground_key = None
        self.prism_setup = None
        self.prism_update_window = None
        self.prism_pair_window = None
        self.prism_devices_store = PrismDevices(self.state_path.parent)
        self.prism_devices = {}
        self.prism_links = {}
        self.prism_registry_error = ""
        self.name_window = None
        self.calendar_window = None
        self.idle_display_window = None
        self.quiet_hours_window = None
        self.clock_error = ""
        self.playback = {}
        self.diagnostic_target = "desktop"
        self.sample_rooms = {}
        self.slide_preview = False
        self.diagnostic_timer = None
        self.calendar_sync = (GoogleCalendarSync(self.state_path.parent / "google-calendar.json")
                              if sys.platform == "win32" else None)
        self.name_listener = None
        self.name_path = self.state_path.parent / "name-alert.json"
        self.name_storage_ok = True
        try:
            self.name_settings = NameAlertSettings.read(self.name_path)
        except (OSError, ValueError, RecursionError):
            self.name_settings = NameAlertSettings()
            self.name_storage_ok = False
        self.activity_path = self.state_path.parent / "codex-activity.json"
        self.activity_endpoint = self.state_path.parent / "codex-endpoint.json"
        self.activity_scope = ActivityScope()
        self.activity_receiver = None
        self.desktop_activity = None
        self.approval_observer = None
        self.usage_monitor = None
        self.usage_preview = None
        self.network_monitor = NetworkMonitor()
        self.connection_preview = None
        self.load_monitor = LoadMonitor()
        self.comfyui_monitor = ComfyUIMonitor(self.model.comfyui_port) if self.model.comfyui_port else None
        self.lm_studio_monitor = LMStudioMonitor(self.model.lm_studio_port) if self.model.lm_studio_port else None
        self.load_preview = None
        self.live_usage_transition = UsageTransition()
        self.test_usage_transition = UsageTransition()
        self.activity_seen = False
        self.activity_error = ""
        self.activity_storage_ok = True
        try:
            self.activity_scope = ActivityScope.read(self.activity_path)
        except (OSError, ValueError):
            self.activity_storage_ok = False
            self.activity_error = "Saved settings could not be read."
        self.start_activity_receiver()
        self.claude_path = self.state_path.parent / "claude-activity.json"
        self.claude_endpoint = self.state_path.parent / "claude-endpoint.json"
        self.claude_scope = ActivityScope()
        self.claude_receiver = None
        self.claude_seen = False
        self.claude_error = ""
        try:
            scope = ActivityScope.read(self.claude_path)
            if scope.mode not in ("off", "project"):
                raise ValueError("Choose a Claude Code project.")
            self.claude_scope = scope
            self.start_claude_activity()
        except (OSError, ValueError):
            self.claude_error = "The Claude Code project watch could not start."
        self.last_persist = None
        self.last_render = None
        self.running = True
        self.schedule_path = self.state_path.parent / 'brightness_schedule.json'
        self.schedule_config = None
        self.schedule = None
        self.schedule_error = ''
        self.schedule_target_text = ''
        self.schedule_storage_ok = True
        self.schedule_last_check = 0.0
        try:
            self.schedule_config = read_schedule(self.schedule_path)
            if self.schedule_config and self.schedule_config['enabled']:
                self.schedule = make_schedule(self.schedule_config)
        except (ValueError, OSError, TypeError) as exc:
            self.schedule_storage_ok = False
            self.schedule_error = f'Brightness schedule not loaded; original retained: {exc}'
        self.view_path = self.state_path.parent / 'prism_view.json'
        self.view_storage_ok = True
        try:
            saved_view = read_view(self.view_path)
        except (ValueError, OSError, TypeError) as exc:
            saved_view = None
            self.view_storage_ok = False
            self.message = f'Prism view settings could not load; original retained. ({exc})'
        self.view_mode = saved_view or 'character'
        self.reload_prisms()
        self.started = self.model.timer.finished or self.model.timer.running or (
            self.model.timer.value != (self.model.timer.duration if self.model.timer.mode == "down" else 0))
        root.title("Desk Buddy — desktop prototype")
        root.configure(bg=BG)
        fit_window(root, px(1080), px(630), min_width=390, min_height=200)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.setup_style()
        self.build()
        scale_layout(root)
        for key, callback in (("<F1>", self.name_alert), ("<F2>", lambda: self.simulate("working")),
                              ("<F3>", lambda: self.simulate("approval")),
                              ("<F4>", lambda: self.simulate("ready")),
                              ("<Control-m>", self.open_compact)):
            root.bind_all(key, lambda event, action=callback: action())
        root.bind("<KeyRelease-F5>", self.acknowledge)
        root.bind("<KeyRelease-F6>", self.open_alert_queue)
        root.bind("<KeyRelease-F11>", lambda event: maximize_or_restore(root))
        self.refresh()

    def setup_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=BG, background=EDGE,
                        foreground=TEXT, arrowcolor=TEXT, padding=px(6), font=(FONT, 11))
        style.map("TCombobox", fieldbackground=[("readonly", BG)],
                  selectbackground=[("readonly", BG)], selectforeground=[("readonly", TEXT)])
        style.configure("Buddy.Horizontal.TProgressbar", troughcolor=BG, background=MINT,
                        bordercolor=BG, lightcolor=MINT, darkcolor=MINT, thickness=px(12))
        style.configure("Prism.Treeview", background=BG, fieldbackground=BG, foreground=TEXT, rowheight=px(24))
        style.configure("Prism.Treeview.Heading", background=EDGE, foreground=TEXT)
        style.map("Prism.Treeview", background=[("selected", EDGE)], foreground=[("selected", TEXT)])
        self.root.option_add("*TCombobox*Listbox.background", BG)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)

    def card(self, parent, **grid):
        f = tk.Frame(parent, bg=CARD, padx=20, pady=12,
                     highlightthickness=1, highlightbackground=EDGE)
        f.grid(**grid)
        return f

    def build(self):
        header = tk.Frame(self.root, bg=BG, padx=12, pady=5)
        header.pack(fill="x")
        self.overview_nav = button(header, "Home", lambda: self.show_section("overview"), padx=7, pady=4)
        self.prisms_nav = button(header, "Prisms", self.show_prism, padx=7, pady=4)
        self.sources_nav = button(header, "Sources", lambda: self.show_section("sources"), padx=7, pady=4)
        for item in (self.overview_nav, self.prisms_nav, self.sources_nav):
            item.pack(side="left", padx=(0, 4))
        self.settings_button = button(header, "Settings ▾", self.open_settings, padx=6, pady=4)
        self.settings_button.pack(side="right")
        self.alert_caption = "Alerts"
        self.alert_nav = button(header, "Alerts", self.open_alert_queue, padx=6, pady=4)
        self.alert_nav.pack(side="right", padx=4)
        self.build_menu()
        for number, nav in enumerate((self.overview_nav, self.prisms_nav, self.sources_nav), 1):
            self.root.bind(f"<Control-Key-{number}>", lambda event, item=nav: item.invoke())
        self.root.bind("<Alt-v>", lambda event: self.open_settings())
        self.page = ScrollPane(self.root, background=BG, min_content_width=px(350))
        shell = self.shell = tk.Frame(self.page.canvas, bg=BG, padx=8, pady=4)
        self.page.set_content(shell)
        self.wide = False
        self.build_previews(shell)
        self.panel = tk.Frame(shell, bg=BG)
        self.panel.columnconfigure(0, weight=1)
        self.panel.grid(row=1, column=0, sticky="new")
        self.sections = {name: tk.Frame(self.panel, bg=BG) for name in
                         ("overview", "display", "sources", "prism", "diagnostics")}
        for section in self.sections.values():
            section.grid(row=0, column=0, sticky="ew")
        self.build_overview(self.sections["overview"])
        self.build_display(self.sections["display"])
        self.build_sources(self.sections["sources"])
        self.build_prism(self.sections["prism"])
        self.build_diagnostics(self.sections["diagnostics"])
        self.footer = label(shell, self.message, 9, MUTED, anchor="w", justify="left", wraplength=700)
        self.footer.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.show_section("overview")
        self.page.canvas.bind("<Configure>", self.reflow_overview, add="+")

    def show_section(self, name):
        self.active_section = name
        if name == "sources":
            self.source_thread_id = None
            self.refresh_sources()
        for key, section in self.sections.items():
            if key == name:
                section.grid()
            else:
                section.grid_remove()
        parent = {"display": "prism"}.get(name, name)
        for key, nav in (("overview", self.overview_nav), ("sources", self.sources_nav),
                         ("prism", self.prisms_nav), ("diagnostics", self.tests_nav)):
            nav.config(bg=MINT if key == parent else EDGE, fg=BG if key == parent else TEXT)
        self.page.canvas.yview_moveto(0)
        self.page.canvas.xview_moveto(0)
        if not self.wide and name != "overview":
            self.page.jump_to(self.panel)

    def build_previews(self, shell):
        rail = self.pet_card = self.card(shell, row=0, column=0, sticky="new")
        rail.config(padx=8, pady=6)
        bar = tk.Frame(rail, bg=CARD)
        bar.pack(fill="x")
        label(bar, "My prisms", 12, bold=True).pack(side="left")
        self.prism_connection = button(bar, "", self.show_prism, padx=5, pady=2)
        self.prism_connection.pack(side="right")
        self.tiles = tk.Frame(rail, bg=CARD)
        self.tiles.pack(fill="x", pady=5)
        self.prism_previews = {}
        self.tile_widgets = {}
        self.refresh_tiles()
        toolbar = tk.Frame(rail, bg=CARD)
        toolbar.pack(fill="x")
        self.tests_nav = button(toolbar, "Test signals…", self.open_tests, padx=5, pady=3)
        self.tests_nav.pack(side="left")
        self.next_slide = button(toolbar, "Next slide ›", self.preview_next, padx=5, pady=3)
        self.next_slide.pack(side="left", padx=3)
        self.clear_tests = button(toolbar, "Clear tests", self.clear_simulations, padx=5, pady=3)
        self.clear_tests.pack(side="right")
        self.diagnostic_title = label(rail, "", 9, MUTED, anchor="w", justify="left")
        self.diagnostic_title.pack(fill="x", before=self.tiles)

    def refresh_tiles(self):
        # Keep the canvas (including animation phase) across a rename or settings edit.
        names = {key: d.name for key, d in self.prism_devices.items()} or {None: "Shared preview"}
        for states in (self.playback, self.sample_rooms):
            for key in states.keys() - names.keys():
                del states[key]
        for key in self.tile_widgets.keys() - names.keys():
            self.tile_widgets.pop(key).frame.destroy()
            del self.prism_previews[key]
        for col in (0, 1):
            self.tiles.columnconfigure(col, weight=int(col < len(names)), uniform="tiles")
        for index, (key, name) in enumerate(names.items()):
            if key not in self.tile_widgets:
                tile = tk.Frame(self.tiles, bg=BG, padx=3, pady=3, highlightthickness=1, highlightbackground=EDGE)
                heading = button(tile, "", lambda k=key: self.select_tile(k), padx=2, pady=2)
                heading.pack(fill="x")
                connection = label(tile, size=9, color=MUTED)
                connection.pack(fill="x")
                canvas = self.prism_previews[key] = self.make_prism_preview(tile)
                canvas.pack()
                canvas.config(cursor="hand2")
                canvas.bind("<Button-1>", lambda e, k=key: self.select_tile(k, e))
                layout = label(tile, size=10, bold=True)
                layout.pack(fill="x")
                detail = label(tile, size=9, color=MUTED)
                detail.pack(fill="x")
                self.tile_widgets[key] = PreviewTile(tile, heading, connection, layout, detail)
                if hasattr(self, "panel"):
                    scale_layout(tile)
            widgets = self.tile_widgets[key]
            widgets.heading.config(text=name + "  ›")
            widgets.frame.grid(row=index//2, column=index%2, sticky="nsew", padx=px(2), pady=px(2))
        if hasattr(self, "panel"):
            self.reflow_overview()

    def select_tile(self, key, event=None):
        if event is not None and self.open_reply_badge(event):
            return
        if key is not None:
            self.prism_list.selection_set(key)
            self.prism_list.focus(key)
            self.prism_list.see(key)
        self.show_prism()

    def open_tests(self):
        self.show_section("diagnostics")
        self.diagnostic_picker.focus_set()

    def build_overview(self, overview):
        overview.columnconfigure(0, weight=1)
        self.timer_card = self.card(overview, row=0, column=0, sticky="ew", pady=(0, 6))
        self.build_timer(self.timer_card)
        self.alert_card = self.card(overview, row=1, column=0, sticky="ew")
        self.build_overview_alerts(self.alert_card)
        self.health_card = self.card(overview, row=2, column=0, sticky="ew", pady=(6, 0))
        button(self.health_card, "Source health  ›", lambda: self.show_section("sources"),
               padx=6, pady=2).pack(anchor="w")
        self.health_text = label(self.health_card, size=10, color=MUTED, anchor="w", justify="left")
        self.health_text.pack(fill="x")
        self.buddy_status = label(self.health_card, size=10, anchor="w", justify="left")
        self.buddy_status.pack(fill="x")

    def build_timer(self, timer):
        timer.columnconfigure(0, weight=1)
        label(timer, "Focus timer", 10, MUTED, True).grid(row=0, column=0, sticky="w")
        self.timer_summary = label(timer, size=11, anchor="w")
        self.timer_summary.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.clock_label = label(timer, size=36, bold=True)
        self.clock_label.grid(row=2, column=0, sticky="w")
        self.progress = ttk.Progressbar(timer, style="Buddy.Horizontal.TProgressbar", maximum=1)
        self.progress.grid(row=3, column=0, sticky="ew", pady=(0, 4))
        self.timer_caption = label(timer, size=10, color=MUTED, justify="left", anchor="w")
        self.timer_caption.grid(row=4, column=0, sticky="ew")
        actions = tk.Frame(timer, bg=CARD)
        actions.grid(row=5, column=0, sticky="w", pady=(5, 0))
        self.start_button = button(actions, "Start", self.toggle_overview_timer, True, padx=7, pady=4)
        self.start_button.grid(row=0, column=0, sticky="w")
        self.timer_edit = button(actions, "Edit timer…", self.edit_overview_timer, padx=7, pady=4)
        self.timer_edit.grid(row=0, column=1, padx=(5, 0))
        self.reset_button = button(actions, "Reset", self.reset_timer_from_overview, padx=7, pady=4)
        self.reset_button.grid(row=0, column=2, padx=(5, 0))

        self.task = tk.StringVar(value=self.model.timer.label)
        self.minutes = tk.StringVar(value=f"{self.model.timer.duration / 60:g}")
        self.mode = tk.StringVar(value="Countdown" if self.model.timer.mode == "down" else "Count up")
        self.timer_editor = editor = tk.Frame(timer, bg=CARD)
        editor.columnconfigure(0, weight=1)
        editor.grid(row=6, column=0, sticky="ew", pady=(6, 0))
        label(editor, "Task name", 10, MUTED).grid(row=0, column=0, sticky="w")
        self.task_entry = ttk.Entry(editor, textvariable=self.task, width=14)
        self.task_entry.grid(row=1, column=0, sticky="ew")
        options = tk.Frame(editor, bg=CARD)
        options.grid(row=2, column=0, sticky="w", pady=(4, 0))
        label(options, "Minutes", 10, MUTED).grid(row=0, column=0, sticky="w")
        self.minute_entry = ttk.Entry(options, textvariable=self.minutes, width=6)
        self.minute_entry.grid(row=1, column=0, sticky="w")
        label(options, "Mode", 10, MUTED).grid(row=0, column=1, sticky="w", padx=(5, 0))
        self.mode_select = ttk.Combobox(options, textvariable=self.mode, values=("Countdown", "Count up"), state="readonly", width=10)
        self.mode_select.grid(row=1, column=1, sticky="w", padx=(5, 0))
        for entry in (self.task_entry, self.minute_entry, self.mode_select):
            entry.bind("<Escape>", lambda event: self.edit_overview_timer())
        self.timer_editor.grid_remove()
        self.timer_expanded = None

    def edit_overview_timer(self):
        if self.timer_editor.winfo_manager():
            self.timer_editor.grid_remove()
            self.timer_edit.config(text="Edit timer…")
            self.timer_edit.focus_set()
        else:
            self.timer_editor.grid()
            self.timer_edit.config(text="Done editing")
            self.task_entry.focus_set()
        return "break"

    def toggle_overview_timer(self):
        if self.model.timer.running:
            self.pause_timer()
        else:
            self.start_timer()

    def reset_timer_from_overview(self):
        self.start_button.focus_set()
        self.reset_timer()

    def build_overview_alerts(self, attention):
        attention.columnconfigure(0, weight=1)
        copy = tk.Frame(attention, bg=CARD)
        copy.grid(row=0, column=0, sticky="ew")
        self.alert_count = label(copy, size=10, color=MUTED, bold=True, anchor="w")
        self.alert_count.pack(fill="x")
        self.alert_title = label(copy, "All clear", 14, bold=True, anchor="w", justify="left")
        self.alert_title.pack(fill="x")
        self.alert_detail = label(copy, size=10, color=MUTED, justify="left", anchor="w")
        self.alert_detail.pack(fill="x")
        self.queue_label = label(copy, size=10, color=MUTED, justify="left", anchor="w")
        self.queue_label.pack(fill="x", pady=(3, 0))
        self.alert_actions = tk.Frame(attention, bg=CARD)
        self.alert_actions.grid(row=1, column=0, sticky="w", pady=(5, 0))
        self.ack_button = button(self.alert_actions, "Got it", self.acknowledge, True, padx=6, pady=4)
        self.queue_button = button(self.alert_actions, "Alert queue  F6", self.open_alert_queue, padx=6, pady=4)
        self.dismiss_button = button(self.alert_actions, "Dismiss all", self.dismiss_all, padx=6, pady=4, state="disabled")
        for item in (self.ack_button, self.queue_button, self.dismiss_button):
            item.pack(side="left", padx=(0, 4))

    def reflow_overview(self, event=None):
        width = max(self.page.canvas.winfo_width(), self.page.min_content_width) - px(16)
        short = self.page.canvas.winfo_height() < px(485)
        self.wide = width >= px(715)
        right = max(px(365), width * 44 // 100) if self.wide else width
        left = width - right - px(8) if self.wide else width
        self.shell.columnconfigure(0, weight=1)
        self.shell.columnconfigure(1, weight=0, minsize=right if self.wide else 0)
        self.panel.grid_configure(row=0 if self.wide else 1, column=int(self.wide),
                                  padx=(px(8), 0) if self.wide else 0,
                                  pady=0 if self.wide else (px(7), 0))
        self.alert_nav.config(text="F6" if width < px(425) else self.alert_caption)
        compact = self.root.winfo_width() < px(360)
        for item in (self.overview_nav, self.prisms_nav, self.sources_nav, self.settings_button):
            item.config(padx=px(2 if compact else 6))
        self.settings_button.config(text="More" if compact else "Settings ▾")
        size = (left-px(22)) // min(2, len(self.tile_widgets)) - px(18)
        # Quantize resizes to keep the sprite cache bounded during continuous window resizing.
        limit = (120 if self.page.canvas.winfo_height() < px(340) else 136) if short else 256
        side = max(88, min(limit, int(size/UI_SCALE)//8*8))
        for key, tile in self.tile_widgets.items():
            self.prism_previews[key].resize(side)
            for item in (tile.heading, tile.layout, tile.detail, tile.connection):
                item.config(wraplength=max(px(96), size-px(4)))
        for card in (self.timer_card, self.alert_card, self.health_card):
            card.config(padx=px(10), pady=px(6 if short else 10))
        self.clock_label.config(font=(FONT, 28 if short else 38, "bold"))
        if short:
            self.queue_label.pack_forget()
        else:
            self.queue_label.pack(fill="x", pady=(px(3), 0))
        for widget in (self.alert_title, self.alert_detail, self.queue_label, self.timer_caption,
                       self.buddy_status, self.health_text):
            widget.config(wraplength=right-px(40))
        self.diagnostic_title.config(wraplength=left-px(24))
        self.footer.config(wraplength=width)

    def build_display(self, display):
        display.columnconfigure(0, weight=1)
        left = self.card(display, row=0, column=0, sticky="ew")
        button(left, "‹ Prisms", self.show_prism, padx=6, pady=3).pack(anchor="w", pady=(0, 6))
        label(left, "SHARED DISPLAY", 10, MINT, True).pack(anchor="w", pady=(0, 3))
        self.view_choice = tk.StringVar(value='Symbol' if self.view_mode == 'symbol' else 'Character')
        self.view_select = ttk.Combobox(left, textvariable=self.view_choice,
                                       values=('Character', 'Symbol'), state='readonly', width=24)
        self.view_select.pack(fill='x')
        self.view_select.bind('<<ComboboxSelected>>', self.choose_view)
        label(left, 'Both views follow the selected built-in pet. Imported pets use Diogenes for prism status artwork.',
              9, MUTED, wraplength=265, justify='left').pack(anchor='w', pady=(3, 0))
        label(left, "PET", 10, MINT, True).pack(anchor="w", pady=(12, 3))
        self.pet_choice = tk.StringVar()
        self.pet_select = ttk.Combobox(left, textvariable=self.pet_choice, state="readonly", width=24)
        self.pet_select.pack(fill="x")
        self.pet_select.bind("<<ComboboxSelected>>", self.choose_pet)
        controls = tk.Frame(left, bg=CARD)
        controls.pack(fill="x", pady=(6, 0))
        button(controls, "Import…", self.import_pet, padx=8).pack(side="left")
        self.delete_pet_button = button(controls, "Delete…", self.delete_pet, padx=8)
        self.delete_pet_button.pack(side="right")
        self.update_pet_choices()
        label(left, "LAYOUT & BRIGHTNESS", 10, MINT, True).pack(anchor="w", pady=(12, 0))
        button(left, "Layouts, clock & carousel…", self.open_prism_sleep, padx=8).pack(fill="x", pady=(5, 0))
        button(left, "Brightness schedule…", self.open_brightness_schedule, padx=8).pack(fill="x", pady=(5, 0))
        label(left, "ALERTS & MOTION", 10, MINT, True).pack(anchor="w", pady=(12, 0))
        button(left, "Shared alert rules…", self.edit_alert_rules, padx=8).pack(fill="x", pady=(5, 0))
        self.prism_pulses = tk.BooleanVar(value=self.model.prism_pulses)
        tk.Checkbutton(left, text="Pulse by default for names and timers", variable=self.prism_pulses,
                       command=self.change_prism_pulses, bg=CARD, fg=TEXT,
                       selectcolor=BG, activebackground=CARD, activeforeground=TEXT,
                       font=(FONT, 10), takefocus=True).pack(anchor="w", pady=(5, 0))
        self.quiet_hours_button = button(left, "", self.open_quiet_hours, padx=8)
        self.quiet_hours_button.pack(anchor="w", pady=(5, 0))
        self.update_quiet_hours_label()
        self.motion = tk.BooleanVar(value=not self.model.reduced_motion)
        tk.Checkbutton(left, text="Gentle animation", variable=self.motion, command=self.change_motion,
                       bg=CARD, fg=TEXT, selectcolor=BG, activebackground=CARD,
                       activeforeground=TEXT, font=(FONT, 10), takefocus=True).pack(anchor="w", pady=(5, 0))

    def show_prism(self):
        self.show_section("prism")
        self.prism_list.focus_set()

    def build_prism(self, prism):
        prism.columnconfigure(0, weight=1)
        panel = self.card(prism, row=0, column=0, sticky="ew")
        header = tk.Frame(panel, bg=CARD)
        header.pack(fill="x")
        self.display_nav = button(header, "Shared defaults…", lambda: self.show_section("display"), padx=6)
        self.display_nav.pack(side="left")
        button(header, "Add prism…", self.open_prism_pair, padx=8).pack(side="right")
        label(panel, "Prisms", 15, bold=True).pack(anchor="w", pady=(8, 0))
        table_row = tk.Frame(panel, bg=CARD)
        table_row.pack(fill="x", pady=(5, 0))
        self.prism_list = ttk.Treeview(table_row, columns=("name", "status", "routing"), show="headings",
                                       selectmode="browse", height=3, style="Prism.Treeview")
        self.prism_list.heading("name", text="Name")
        self.prism_list.heading("status", text="Connection")
        self.prism_list.heading("routing", text="Delivery")
        self.prism_list.column("name", width=px(94), minwidth=px(65))
        self.prism_list.column("status", width=px(110), minwidth=px(75))
        self.prism_list.column("routing", width=px(76), minwidth=px(60))
        self.prism_list.pack(side="left", fill="x", expand=True)
        scroll = ttk.Scrollbar(table_row, orient="vertical", command=self.prism_list.yview)
        scroll.pack(side="right", fill="y")
        self.prism_list.configure(yscrollcommand=scroll.set)
        self.prism_list.bind("<<TreeviewSelect>>", lambda _: self.render())
        self.room_heading = label(panel, "SELECTED PRISM", 11, MINT, True, wraplength=280, justify="left")
        self.room_heading.pack(anchor="w", pady=(10, 2))
        actions = tk.Frame(panel, bg=CARD)
        actions.pack(fill="x")
        for index, (text, action) in enumerate((
            ("Display settings…", self.edit_prism_display), ("Sources & alerts…", self.edit_prism_routing),
            ("Test this prism", self.test_selected_prism), ("Rename…", self.rename_prism),
        )):
            button(actions, text, action, padx=8).grid(row=index//2, column=index%2, sticky="w", pady=(4, 0))
        self.prism_status = label(panel, size=10, color=MUTED, anchor="w", justify="left", wraplength=290)
        self.prism_status.pack(fill="x", pady=6)
        label(panel, "CONNECTION & FIRMWARE", 10, MINT, True).pack(anchor="w", pady=(8, 3))
        tools = tk.Frame(panel, bg=CARD)
        tools.pack(fill="x")
        for index, (text, action) in enumerate((("Prism setup…", self.open_prism_setup),
                                                ("Change address…", self.change_prism_address),
                                                ("Prism firmware…", self.open_prism_update))):
            button(tools, text, action, padx=8).grid(row=index//2, column=index%2, sticky="w", pady=(4, 0))

    def build_sources(self, sources):
        sources.columnconfigure(0, weight=1)
        panel = self.card(sources, row=0, column=0, sticky="ew")
        panel.columnconfigure(0, weight=1)
        label(panel, "Sources", 15, bold=True).grid(row=0, column=0, sticky="w")
        self.service_button = button(panel, "Pets & outages…", self.open_services, padx=4, pady=2)
        self.service_button.grid(row=0, column=1, sticky="e")
        button(panel, "Routing…", self.show_prism, padx=4, pady=2).grid(row=0, column=2, sticky="e")
        self.source_labels = {}
        self.source_buttons = {}
        self.source_windows = {}
        self.source_thread_id = None
        for index, (name, action) in enumerate((
            ("Codex", self.open_codex_activity), ("Claude Code", self.open_claude_activity),
            ("Google Calendar", self.open_google_calendar),
            ("ComfyUI", self.configure_comfyui), ("LM Studio", self.configure_lm_studio),
            ("Name alerts", self.open_name_alerts),
        )):
            row = index * 3 + 1
            label(panel, name, 11, bold=True).grid(row=row, column=0, sticky="w", pady=(1, 0))
            summary = label(panel, size=10, color=MUTED, anchor="w", justify="left")
            summary.grid(row=row+1, column=0, sticky="ew", padx=(0, 6))
            status = label(panel, size=10, anchor="w", justify="left", wraplength=145)
            status.grid(row=row, column=1, rowspan=2, sticky="w", padx=(0, 8))
            configure = button(panel, "Configure…", lambda n=name, a=action: self.configure_source(n, a),
                               padx=8, pady=3)
            configure.grid(row=row, column=2, rowspan=2, sticky="e")
            if name == "Google Calendar" and self.calendar_sync is None:
                configure.config(state="disabled")
            self.source_labels[name] = (summary, status)
            self.source_buttons[name] = configure
            if name != "Name alerts":
                tk.Frame(panel, bg=EDGE, height=1).grid(row=row+2, column=0, columnspan=3,
                                                        sticky="ew", pady=(1, 0))
        def resize(event):
            narrow = event.width < px(515)
            for index, (summary, status) in enumerate(self.source_labels.values()):
                row = index * 3 + 1
                status.grid_configure(row=row, column=1, rowspan=1 if narrow else 2)
                summary.grid_configure(columnspan=2 if narrow else 1)
                summary.config(wraplength=max(px(130), event.width-px(155 if narrow else 315)))
        panel.bind("<Configure>", resize)

    def open_services(self):
        if getattr(self, "service_window", None) and self.service_window.winfo_exists():
            self.service_window.lift()
            return self.service_window
        win = self.service_window = tk.Toplevel(self.root)
        win.title("Service pets & outages")
        win.transient(self.root)
        fit_window(win, px(462), px(566))
        actions = ttk.Frame(win, padding=px(8))
        actions.pack(side="bottom", fill="x")
        page = ScrollPane(win, background=CARD)
        form = tk.Frame(page.canvas, bg=CARD, padx=px(14), pady=px(10))
        page.set_content(form)
        form.columnconfigure(1, weight=1)
        pets, modes = {}, {}

        def section(row, title, text):
            label(form, title, 12, MINT, True).grid(row=row, column=0, columnspan=2, sticky="w")
            label(form, text, 10, MUTED, justify="left", wraplength=px(278)).grid(
                row=row+1, column=0, columnspan=2, sticky="w", pady=(0, px(6)))

        def selector(row, key, choices, value):
            label(form, SOURCES[key], 10).grid(row=row, column=0, sticky="w", padx=(0, px(6)))
            field = ttk.Combobox(form, values=tuple(choices.values()), state="readonly", width=16)
            field.current(tuple(choices).index(value))
            field.grid(row=row, column=1, sticky="ew", pady=px(2))
            return field

        section(0, "Pet during activity", "Each prism uses the pet for its current activity. Idle returns to the shared pet.")
        for row, key in enumerate(PET_SOURCES, 2):
            pets[key] = selector(row, key, PETS, self.model.services.pets.get(key, "default"))
        start = 2 + len(pets)
        section(start, "If unavailable", "Silent keeps watching. Brief notices shrink to a badge after five seconds.")
        for row, key in enumerate(SERVICES, start+2):
            modes[key] = selector(row, key, MODES, self.model.services.mode(key))
        label(form, "NET · Internet     CX · Codex     CUI · ComfyUI     LM · LM Studio", 9,
              MUTED, justify="left", wraplength=px(275)).grid(row=start+2+len(modes), column=0,
                                                            columnspan=2, sticky="w", pady=px(6))

        def save():
            previous = self.model.services
            self.model.services = ServiceOptions(
                {key: tuple(PETS)[field.current()] for key, field in pets.items() if field.current()},
                {key: tuple(MODES)[field.current()] for key, field in modes.items()})
            if not self.persist():
                self.model.services = previous
                messagebox.showerror("Service settings", "Could not save service settings.", parent=win)
                return
            win.destroy()
            self.render()

        ttk.Button(actions, text="Save", command=save).pack(side="right")
        ttk.Button(actions, text="Cancel", command=win.destroy).pack(side="right", padx=px(6))
        win.bind("<Escape>", lambda _: win.destroy())
        pets["codex"].focus_set()
        return win

    def configure_source(self, name, action):
        window = self.source_windows.get(name)
        if window is not None and window.winfo_exists():
            window.lift()
            window.focus_set()
            return
        origin = self.source_buttons[name]
        origin.focus_set()
        window = action()
        if window is None:  # Local port prompts are modal.
            origin.focus_set()
            return
        self.source_windows[name] = window
        window.transient(self.root)
        def closed(event):
            if event.widget == window:
                self.source_windows.pop(name, None)
                if self.running and self.active_section == "sources":
                    self.root.after_idle(origin.focus_set)
        window.bind("<Destroy>", closed, add="+")
        window.focus_set()

    def refresh_sources(self):
        scope = self.activity_scope
        if scope.mode == "thread" and scope.thread_id != self.source_thread_id:
            self.source_thread_id = scope.thread_id
            self.source_thread_title = dict(recent_desktop_threads(thread_id=scope.thread_id)).get(scope.thread_id) or scope.thread_id
        scope_text = {"off": "No scope selected", "profile": "Windows profile",
                      "project": f"Project · {Path(scope.project).name or scope.project}"}
        target = f"Thread · {self.source_thread_title}" if scope.mode == "thread" else scope_text[scope.mode]
        codex_status = "Off"
        if self.activity_error:
            codex_status = "Unavailable"
        elif self.activity_receiver:
            codex_status = self.desktop_activity.status if self.desktop_activity else "Waiting for trusted hooks"
            if codex_status == "Watching local Desktop activity" or (not self.desktop_activity and self.activity_seen):
                codex_status = "Watching"

        sync = self.calendar_sync
        count = len(sync.selected) if sync else 0
        calendar_status = sync.status if sync else "Windows only"
        queue = self.comfyui_monitor.snapshot if self.comfyui_monitor else None
        queue_status = "Off"
        if queue:
            queue_status = {None: "Checking…", False: "Offline", True: "Online"}[queue.reachable]
            if queue.reachable and (queue.running or queue.queued):
                queue_status = f"{queue.running} running · {queue.queued} queued"
        for name, summary, status in (
            ("Codex", target, codex_status),
            ("Claude Code", Path(self.claude_scope.project).name or "No project selected",
             "Unavailable" if self.claude_error else
             ("Watching" if self.claude_seen else "Waiting for hooks") if self.claude_receiver else "Off"),
            ("Google Calendar", f"{count} calendar{'s' if count != 1 else ''} selected", calendar_status),
            ("ComfyUI", f"Local queue · port {self.model.comfyui_port}" if queue else "Local queue", queue_status),
            ("LM Studio", f"Local server · port {self.model.lm_studio_port}" if self.lm_studio_monitor else "Local server",
             self.lm_studio_monitor.status if self.lm_studio_monitor else "Off"),
            ("Name alerts", self.name_settings.device, self.name_listener.status if self.name_listener else "Off"),
        ):
            description, indicator = self.source_labels[name]
            if description.cget("text") != summary:
                description.config(text=summary)
            if indicator.cget("text") != status:
                indicator.config(text=status, fg=AMBER if status in ("Offline", "Unavailable", "Access restricted") else TEXT)

        monitored = []
        for name, (_, indicator) in self.source_labels.items():
            status = indicator.cget("text")
            key = next((k for k, service in SERVICES.items() if name == service), None)
            if key and self.model.services.mode(key) == "silent" and status in ("Offline", "Unavailable"):
                continue
            if status not in ("Off", "Windows only", "Not connected"):
                monitored.append(f"{name} · {status}")
        self.health_text.config(text="\n".join(monitored) or "Manage watchers in Sources")

    def build_diagnostics(self, diagnostics):
        diagnostics.columnconfigure(0, weight=1)
        tests = self.card(diagnostics, row=0, column=0, sticky="new")
        label(tests, "TRY THE SIGNALS", 10, BLUE, True).pack(anchor="w")
        label(tests, "Send tests to", 10, MUTED).pack(anchor="w", pady=(7, 2))
        self.diagnostic_picker = ttk.Combobox(tests, state="readonly", width=25)
        self.diagnostic_picker.pack(fill="x")
        self.diagnostic_picker.bind("<<ComboboxSelected>>", self.choose_diagnostic_target)
        self.refresh_diagnostic_targets()
        label(tests, "Changing destinations clears tests. Each prism still follows its source and alert rules.",
              10, MUTED, wraplength=290, justify="left").pack(anchor="w", pady=(4, 0))
        signals = tk.Frame(tests, bg=CARD)
        signals.pack(fill="x", pady=(10, 0))
        self.demo_session = tk.StringVar(value="Coding")
        ttk.Combobox(signals, textvariable=self.demo_session, values=("Coding", "Writing"),
                     width=10, state="readonly").pack(anchor="w")
        test_actions = tk.Frame(tests, bg=CARD)
        test_actions.pack(fill="x", pady=(7, 0))
        test_buttons = [
            button(test_actions, text, callback, padx=6)
            for text, callback in (("Working  F2", lambda: self.simulate("working")),
                                   ("Approval  F3", lambda: self.simulate("approval")),
                                   ("Question", lambda: self.simulate("question")),
                                   ("Reply ready  F4", lambda: self.simulate("ready")),
                                   ("Interrupted", lambda: self.simulate("interrupted")),
                                   ("Test name alert  F1", self.name_alert),
                                   ("Test calendar alert", self.calendar_alert),
                                   ("Cycle usage test", self.cycle_usage_test),
                                   ("Cycle connection test", self.cycle_connection_test),
                                   ("Cycle load test", self.cycle_load_test),
                                   ("Clear test signals", self.clear_simulations))
        ]
        self.quick_button = button(test_actions, "10 sec test", self.quick_timer, padx=6)
        test_buttons.append(self.quick_button)
        for index, action in enumerate(test_buttons):
            action.grid(row=index // 2, column=index % 2, sticky="w")

        self.counters = label(tests, size=10, color=MUTED)
        self.counters.pack(anchor="w", pady=(10, 0))
        self.session_summary = label(tests, size=10, color=MUTED, justify="left", wraplength=290)
        self.session_summary.pack(anchor="w")

    def refresh_diagnostic_targets(self):
        self.diagnostic_ids = ("desktop", None, *self.prism_devices)
        self.diagnostic_picker.configure(values=("Desktop only", "All prisms",
                                                 *(f"Prism · {d.name}" for d in self.prism_devices.values())))
        if self.diagnostic_target not in self.diagnostic_ids:
            self.diagnostic_target = "desktop"
            self.reset_test_signals()
        self.diagnostic_picker.current(self.diagnostic_ids.index(self.diagnostic_target))

    def choose_diagnostic_target(self, event=None):
        index = self.diagnostic_picker.current()
        if index >= 0 and self.diagnostic_target != self.diagnostic_ids[index]:
            self.diagnostic_target = self.diagnostic_ids[index]
            self.clear_simulations()

    def build_menu(self):
        view = self.settings_menu = tk.Menu(self.root, tearoff=False)
        view.add_command(label="Maximize / Restore", accelerator="F11",
                         command=lambda: maximize_or_restore(self.root))
        view.add_command(label="Floating view", accelerator="Ctrl+M", command=self.open_compact)
        if sys.platform == "win32":
            view.add_command(label="Hide main window to tray", command=self.hide_to_tray)
            self.start_at_login = tk.BooleanVar(master=self.root)
            state = "normal"
            try:
                self.start_at_login.set(startup_enabled())
            except OSError:
                state = "disabled"
            view.add_checkbutton(label="Start at Windows sign-in", variable=self.start_at_login,
                                 state=state, command=self.toggle_startup)
        view.add_command(label="Alert queue…", accelerator="F6", command=self.open_alert_queue)

    def open_settings(self):
        button = self.settings_button
        self.settings_menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    def update_pet_choices(self):
        self.pet_entries = self.library.entries()
        self.pet_select["values"] = list(self.pet_entries.values())
        self.pet_choice.set(self.pet_entries.get(self.selected_pet, "Command-line pet (temporary)"))
        self.delete_pet_button.config(state="normal" if self.selected_pet not in (None, "robot", "diogenes") else "disabled")

    def choose_view(self, event=None):
        mode = 'symbol' if self.view_choice.get() == 'Symbol' else 'character'
        if not self.view_storage_ok:
            self.view_choice.set('Symbol' if self.view_mode == 'symbol' else 'Character')
            messagebox.showerror('Prism view unavailable', 'The saved view setting could not be read. Move it aside before saving a new one.', parent=self.root)
            return
        try:
            write_view(self.view_path, mode)
        except OSError as exc:
            self.view_choice.set('Symbol' if self.view_mode == 'symbol' else 'Character')
            messagebox.showerror('Could not save prism view', str(exc), parent=self.root)
            return
        self.view_mode = mode
        for preview in self.prism_previews.values():
            preview.symbol_view = mode == 'symbol'
        if self.compact is not None:
            self.compact_buddy.symbol_view = mode == 'symbol'
        self.render()

    def reload_prisms(self, select=None):
        try:
            devices = self.prism_devices_store.read()
        except (OSError, ValueError) as exc:
            self.prism_registry_error = f"Could not load the prism list. {exc}"
            return
        self.prism_registry_error = ""
        pairings = {identity: device.pairing for identity, device in devices.items()}
        for identity, link in list(self.prism_links.items()):
            if pairings.get(identity) != (link.host, link.key):
                link.close()
                del self.prism_links[identity]
        for identity, pairing in pairings.items():
            if pairing and identity not in self.prism_links:
                link = PrismLink(*pairing)
                self.prism_links[identity] = link
            if pairing:
                fixed = devices[identity].settings.brightness
                if fixed is not None:
                    self.prism_links[identity].set_schedule(fixed, f"fixed_{fixed}")
                elif not self.schedule and not self.schedule_error and (
                        self.schedule_config or devices[identity].brightness_managed):
                    self.prism_links[identity].set_schedule(None, None, force_clear=True)
        self.prism_devices = devices
        self.schedule_last_check = 0.0
        if hasattr(self, 'prism_list'):
            self.refresh_diagnostic_targets()
            self.refresh_prism_list()
            self.refresh_tiles()
            if select in devices:
                self.prism_list.selection_set(select)
                self.prism_list.see(select)
            self.update_brightness_schedule()
            self.render()

    def refresh_prism_list(self):
        table = self.prism_list
        for identity in set(table.get_children()) - self.prism_devices.keys():
            table.delete(identity)
        for identity, device in self.prism_devices.items():
            link = self.prism_links.get(identity)
            values = (device.name, link.status if link else "Not paired",
                      "Mirror" if device.routing == Routing() else "Custom")
            if not table.exists(identity):
                table.insert("", "end", iid=identity, values=values)
            elif table.item(identity, "values") != values:
                table.item(identity, values=values)
        if not table.selection() and self.prism_devices:
            table.selection_set(next(iter(self.prism_devices)))

    def selected_prism(self):
        selection = self.prism_list.selection()
        return self.prism_devices.get(selection[0]) if selection else None

    def test_selected_prism(self):
        device = self.selected_prism()
        if device:
            self.diagnostic_picker.current(self.diagnostic_ids.index(device.id))
            self.choose_diagnostic_target()
            self.open_tests()

    def edit_prism_routing(self):
        device = self.selected_prism()
        if not device:
            messagebox.showinfo("Sources & alerts", "Select a paired prism first.", parent=self.root)
            return

        def save(routing):
            self.prism_devices_store.set_routing(device.id, routing)
            self.reload_prisms(device.id)

        return open_routing_window(self.root, self.model.alert_rules, save, device)

    def edit_alert_rules(self, parent=None):
        def save(rules):
            previous = self.model.alert_rules
            self.model.alert_rules = rules
            if not self.persist():
                self.model.alert_rules = previous
                raise ValueError("Could not save the shared alert rules.")
            self.render()

        return open_routing_window(parent or self.root, self.model.alert_rules, save)

    def edit_prism_display(self):
        target = self.selected_prism()
        if not target:
            messagebox.showinfo("Display settings", "Select a paired prism first.", parent=self.root)
            return

        def save(settings):
            self.prism_devices_store.set_display(target.id, settings)
            self.reload_prisms(target.id)

        return open_prism_settings(self.root, target, self.model, self.view_mode, save,
                                   self.make_prism_preview, self.draw_sample_clock)

    def open_prism_pair(self):
        if self.prism_pair_window is not None and self.prism_pair_window.winfo_exists():
            self.prism_pair_window.lift()
            return
        try:
            self.prism_pair_window = open_prism_pair(
                self.root, self.prism_devices_store, self.reload_prisms,
                lambda port: self.open_prism_setup(unpaired=True, port=port))
        except ImportError:
            messagebox.showerror("Prism pairing unavailable", "Prism pairing requires the USB serial package.",
                                 parent=self.root)

    def rename_prism(self):
        target = self.selected_prism()
        if not target:
            return
        name = simpledialog.askstring("Rename prism", "Prism name", initialvalue=target.name, parent=self.root)
        if name is None:
            return
        try:
            self.prism_devices_store.rename(target.id, name)
            self.reload_prisms(target.id)
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("Could not rename prism", str(exc), parent=self.root)

    def change_prism_address(self):
        target = self.selected_prism()
        pairing = target.pairing if target else None
        if not pairing:
            return
        address = simpledialog.askstring("Change prism address", f"IP address for {target.name}",
                                         initialvalue=pairing[0], parent=self.root)
        if address is None:
            return
        try:
            self.prism_devices_store.change_address(target.id, address)
            self.reload_prisms(target.id)
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("Could not change prism address", str(exc), parent=self.root)

    def open_prism_setup(self, *, unpaired=False, port=""):
        target = None if unpaired else self.selected_prism()
        if self.prism_setup is not None and self.prism_setup.winfo_exists():
            self.prism_setup.lift()
            if self.prism_setup_target != target:
                messagebox.showinfo("Prism setup is open", "Close the current setup before opening another prism.",
                                    parent=self.prism_setup)
            return
        try:
            from firmware.prism_test.setup_prism import open_prism_setup
            remembered_port, mac = target.usb_details() if target else ("", "")
            self.prism_setup_target = target
            self.prism_setup = open_prism_setup(
                self.root, target.directory if target else self.state_path.parent,
                name=target.name if target else "Unpaired prism",
                usb_port=port or remembered_port or "COM3", expected_mac=mac,
                allow_network_trial=target is not None,
                on_address_changed=(lambda: self.reload_prisms(target.id)) if target else None,
            )
        except ImportError as exc:
            messagebox.showerror("Prism setup unavailable",
                                 f"Prism setup requires the USB serial package. {exc}", parent=self.root)

    def open_prism_update(self):
        target = self.selected_prism()
        if target is None:
            messagebox.showinfo("Prism firmware", "Pair a prism and select it first.", parent=self.root)
            return
        window = self.prism_update_window
        if window is not None and window.winfo_exists():
            window.lift()
            if self.prism_update_target != target:
                messagebox.showinfo("Prism firmware window is open", "Close it before selecting another prism.",
                                    parent=window)
        else:
            self.prism_update_target = target
            self.prism_update_window = open_prism_update(self.root, target.directory, name=target.name,
                                                        usb_port=target.usb_details()[0] or "COM3")

    def start_claude_activity(self):
        if self.claude_scope.mode == "project":
            self.claude_receiver = claude_receiver(self.claude_endpoint, self.claude_scope.project)

    def switch_claude_project(self, project):
        scope = ActivityScope("project", str(Path(project).resolve())) if project else ActivityScope()
        if project:
            if not Path(scope.project).is_dir():
                raise ValueError("The project folder is unavailable.")
            configure_claude_hooks(scope.project, self.claude_endpoint)
        if self.claude_scope.mode == "project" and self.claude_scope != scope:
            configure_claude_hooks(self.claude_scope.project, self.claude_endpoint, remove=True)
        scope.write(self.claude_path)
        if self.claude_receiver:
            self.claude_receiver.close()
        self.claude_receiver = None
        self.claude_scope = scope
        self.model.clear_claude_activity()
        self.claude_seen = False
        self.claude_error = ""
        try:
            self.start_claude_activity()
        except (OSError, ValueError):
            self.claude_error = "The Claude Code project watch could not start."
            raise
        self.render()

    def open_claude_activity(self):
        window = tk.Toplevel(self.root)
        window.title("Claude Code activity")
        page = ScrollPane(window)
        content = ttk.Frame(page.canvas, padding=16)
        page.set_content(content)
        ttk.Label(content, text="Watch one local Claude Code project. Desk Buddy adds activity hooks to "
                  "the project's local Claude settings.", wraplength=355).pack(anchor="w")
        detail = tk.StringVar(window)
        ttk.Label(content, textvariable=detail, wraplength=355).pack(anchor="w", pady=(8, 0))

        def refresh():
            detail.set(self.claude_error or self.claude_scope.project or "Project watch is off.")
            stop.state(("!disabled" if self.claude_scope.mode == "project" else "disabled",))

        def apply(project):
            try:
                self.switch_claude_project(project)
            except (OSError, ValueError, RuntimeError):
                detail.set("Could not update the project watch. Check the folder and its local Claude settings.")
            else:
                refresh()

        def browse():
            project = filedialog.askdirectory(parent=window, title="Choose a Claude Code project",
                                              initialdir=self.claude_scope.project or None)
            if project:
                apply(project)

        ttk.Button(content, text="Watch project…", command=browse).pack(anchor="w", pady=(8, 0))
        stop = ttk.Button(content, text="Remove hooks and stop watching", command=lambda: apply(""))
        stop.pack(anchor="w", pady=(6, 0))
        ttk.Button(content, text="Close", command=window.destroy).pack(anchor="e", pady=(8, 0))
        window.bind("<Escape>", lambda event: window.destroy())
        refresh()
        content.update_idletasks()
        fit_window(window, content.winfo_reqwidth() + px(20), content.winfo_reqheight() + px(8))
        return window

    def start_activity_receiver(self):
        if self.activity_scope.mode == "off":
            return
        self.usage_monitor = UsageMonitor()
        try:
            watcher = DesktopActivity(self.activity_scope)
        except (OSError, ValueError):
            watcher = None
        try:
            self.activity_receiver = ActivityReceiver(
                self.activity_endpoint, self.activity_scope,
                is_background_session=watcher.is_background_thread if watcher else None,
                includes_approval_thread=watcher.includes_thread if watcher else None,
                tracks_desktop_lifecycle=watcher.tracks_lifecycle if watcher else None,
            )
        except (OSError, ValueError):
            self.activity_error = "Could not start the local receiver."
            return
        self.desktop_activity = watcher
        if watcher:
            watcher.start(self.activity_receiver.submit)
            self.approval_observer = ApprovalObserver(watcher, self.activity_receiver.submit)

    def stop_activity_receiver(self):
        if self.usage_monitor:
            self.usage_monitor.close()
            self.usage_monitor = None
        if self.approval_observer:
            self.approval_observer.close()
            self.approval_observer = None
        if self.desktop_activity:
            self.desktop_activity.close()
            self.desktop_activity = None
        if self.activity_receiver:
            self.activity_receiver.close()
            self.activity_receiver = None

    def activity_status(self):
        if self.activity_error:
            return f"Codex activity unavailable. {self.activity_error}"
        if not self.activity_receiver:
            return "Codex activity off · test signals only"
        scope = {"thread": "Selected thread", "project": "Selected project", "profile": "Windows profile"}[self.activity_scope.mode]
        if self.activity_scope.mode == "thread" and self.desktop_activity:
            detail = self.desktop_activity.status
        elif self.activity_seen:
            detail = "Receiving events"
        elif self.desktop_activity:
            detail = self.desktop_activity.status
        else:
            detail = "Waiting for trusted hooks"
        approvals = f"{self.approval_observer.status} (experimental)" if self.approval_observer else ""
        return "\n".join(line for line in (f"Codex activity · {scope}", detail, approvals) if line)

    def open_codex_activity(self):
        window = tk.Toplevel(self.root)
        window.title("Codex activity")
        page = ScrollPane(window)
        content = ttk.Frame(page.canvas, padding=16)
        page.set_content(content)
        names = {"off": "Off", "thread": "One thread", "project": "One project", "profile": "Windows profile"}
        mode = tk.StringVar(value=names[self.activity_scope.mode])
        project = tk.StringVar(value=self.activity_scope.project)
        thread = tk.StringVar(value=self.activity_scope.thread_id)
        detail = tk.StringVar(value=self.activity_status())
        ttk.Label(content, text="Watch local Codex activity").grid(row=0, column=0, sticky="w")
        ttk.Combobox(content, state="readonly", textvariable=mode, values=tuple(names.values())
                     ).grid(row=0, column=1, sticky="ew", padx=(8, 0))
        ttk.Label(content, text="Project folder").grid(row=1, column=0, sticky="w", pady=8)
        entry = ttk.Entry(content, textvariable=project, width=36)
        entry.grid(row=1, column=1, sticky="ew", padx=(8, 0))

        def browse():
            folder = filedialog.askdirectory(parent=window, initialdir=project.get() or None)
            if folder:
                project.set(folder)

        browse_button = ttk.Button(content, text="Browse…", command=browse)
        browse_button.grid(row=1, column=2, padx=(8, 0))

        thread_choices = {}
        ttk.Label(content, text="Local thread").grid(row=2, column=0, sticky="w", pady=8)
        picker = ttk.Combobox(content, textvariable=thread, width=36)
        picker.grid(row=2, column=1, columnspan=2, sticky="ew", padx=(8, 0))
        hint = ttk.Label(content, text="Filter by name, or paste a Codex thread link or ID.", foreground=MUTED)
        hint.grid(row=3, column=1, columnspan=2, sticky="w", padx=(8, 0))

        def filter_threads(*_):
            choice = thread.get().strip()
            query = "" if choice in thread_choices else choice.casefold()
            picker.configure(values=tuple(label for label in thread_choices if query in label.casefold()))

        def load_threads():
            choice = thread_choices.get(thread.get(), thread.get())
            thread_choices.clear()
            entries = recent_desktop_threads()
            title_counts = Counter(title for _, title in entries)
            for thread_id, title in entries:
                label = title if title_counts[title] == 1 else f"{title} · {thread_id[-8:]}"
                if label in thread_choices:
                    label = f"{label} ({thread_id})"
                thread_choices[label] = thread_id
            thread.set(next((label for label, thread_id in thread_choices.items() if thread_id == choice), choice))

        thread.trace_add("write", filter_threads)
        picker.configure(postcommand=load_threads)

        def update_fields(*args):
            state = "normal" if mode.get() == names["project"] else "disabled"
            entry.configure(state=state)
            browse_button.configure(state=state)
            follow_thread = mode.get() == names["thread"]
            picker.configure(state="normal" if follow_thread else "disabled")
            if follow_thread:
                load_threads()
                hint.grid()
            else:
                hint.grid_remove()

        mode.trace_add("write", update_fields)
        update_fields()
        ttk.Label(content, textvariable=detail, wraplength=430, justify="left").grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))

        def save():
            if not self.activity_storage_ok:
                detail.set("Move the unreadable activity settings file aside before saving.")
                return
            try:
                selected_mode = next(key for key, name in names.items() if name == mode.get())
                selection = thread.get().strip()
                thread_id = self.activity_scope.thread_id
                if selected_mode == "thread":
                    thread_id = thread_choices.get(selection) or parse_thread_reference(selection)
                scope = ActivityScope(selected_mode, project.get().strip(), thread_id)
                scope.write(self.activity_path)
            except (OSError, ValueError) as exc:
                detail.set(str(exc))
                return
            if scope != self.activity_scope or (scope.mode != "off" and self.activity_receiver is None):
                self.stop_activity_receiver()
                self.activity_scope = scope
                self.activity_seen = False
                self.activity_error = ""
                self.model.clear_codex_activity()
                self.start_activity_receiver()
                self.changed()
            if selected_mode == "thread":
                thread.set(next((label for label, id_ in thread_choices.items() if id_ == thread_id), thread_id))
            detail.set(self.activity_status())

        ttk.Button(content, text="Save", command=save).grid(row=5, column=0, sticky="w", pady=(12, 0))
        ttk.Button(content, text="Close", command=window.destroy).grid(row=5, column=2, sticky="e", pady=(12, 0))
        content.columnconfigure(1, weight=1)
        content.update_idletasks()
        fit_window(window, content.winfo_reqwidth() + px(20), content.winfo_reqheight() + px(8))
        return window

    def open_prism_sleep(self):
        if self.idle_display_window is not None and self.idle_display_window.winfo_exists():
            self.idle_display_window.lift()
            return
        self.idle_display_window = open_idle_clock_window(self.root, self.model, self.save_prism_idle,
                                                         self.make_prism_preview, self.draw_sample_clock,
                                                         lambda: self.edit_alert_rules(self.idle_display_window))

    def save_prism_idle(self, sleep, minutes, options, graph="", default_graph="",
                        carousel=CarouselOptions(), keep_default=False):
        model = self.model
        previous = (model.prism_idle_sleep, model.prism_idle_minutes, model.idle_clock,
                    model.idle_graph, model.default_graph, model.carousel, model.keep_default_display)
        model.prism_idle_sleep, model.prism_idle_minutes, model.idle_clock = sleep, minutes, options
        model.idle_graph, model.default_graph = graph, default_graph
        model.carousel, model.keep_default_display = carousel, keep_default
        if not self.persist():
            (model.prism_idle_sleep, model.prism_idle_minutes, model.idle_clock,
             model.idle_graph, model.default_graph, model.carousel, model.keep_default_display) = previous
            return "The idle display setting could not be saved."
        self.render()
        return self.clock_error

    def activity_art(self, choice):
        if choice == "robot":
            return None
        return self.prism_pet if choice == "diogenes" else self.pet

    def sync_prism_displays(self, rooms, history, frames=None):
        options = self.model.idle_clock
        if getattr(self, "clock_options", None) != options:
            self.clock_options = options
            self.clock_payloads = {}
        carousel = self.model.carousel
        self.clock_error = self.graph_error = ""
        for identity, link in self.prism_links.items():
            room = rooms[identity]
            choice = frames[identity].output.feed.pet if frames else "default"
            pet = self.activity_art(choice)
            views = (carousel.views if carousel.enabled and self.prism_devices[identity].settings.default is None
                     else (room.default,))
            artwork = None
            if room.idle != "blank" or any(v in PET_MODES or v in ("main", "overlay") for v in views):
                if pet not in self.clock_payloads:
                    try:
                        self.clock_payloads[pet] = ClockArtwork(replace(options, placement="idle"), pet).payload()
                    except (ImportError, OSError, ValueError):
                        self.clock_payloads[pet] = None
                artwork = self.clock_payloads[pet]
                if artwork is None:
                    self.clock_error = "Clock artwork could not load. Check the image tools and selected pet."
            link.set_display_mode(room.view)
            link.set_alert_pulses(room.pulses, room.quiet)
            link.set_usage_animation(room.motion)
            # SYMBOLS is persistent. V13 carries the activity override in RAM.
            link.set_symbol_style("robot" if self.pet is None else "diogenes", options.legend)
            link.set_idle_sleep(room.minutes if room.idle == "blank" else 0)
            minutes = room.minutes if room.idle not in ("keep", "blank") and artwork is not None else 0
            link.set_idle_clock(minutes, artwork, placement=room.placement, transparent=options.transparent)
            for main, mode in zip((False, True), room.graphs):
                try:
                    image = graph_png(mode, history, main) if mode else None
                except (ImportError, OSError, ValueError):
                    self.graph_error = "Prism graph artwork could not load."
                    image = None
                delay = 0 if main or image is None else room.minutes
                link.set_idle_graph(delay, mode if image else "", image, main=main)

    def set_preview_pet(self, canvas, choice="default"):
        canvas.clock_pet = self.activity_art(choice)
        canvas.pet = None if canvas.clock_pet is None else self.prism_pet
        canvas.symbol_pack = "robot" if canvas.pet is None else "diogenes"
        canvas.symbol_view = self.view_mode == "symbol"

    def make_prism_preview(self, parent):
        canvas = Buddy(parent, prism=True)
        self.set_preview_pet(canvas)
        return canvas

    def preview_clock_art(self, options, owner):
        pet = getattr(owner, "clock_pet", self.pet)
        key = options, pet
        if getattr(owner, "preview_clock_key", None) != key:
            try:
                owner.preview_clock = ClockArtwork(options, pet)
            except (OSError, ImportError, ValueError):
                owner.preview_clock = None
            owner.preview_clock_key = key
        return owner.preview_clock

    def graph_history(self):
        history = self.load_monitor.history.snapshot(time.monotonic())
        return history if isinstance(history, tuple) else EMPTY_HISTORY

    def draw_graph(self, canvas, mode, history, snapshot, *, main=False, offline=False, queued=0, motion=None):
        from PIL import ImageTk
        pet = getattr(canvas, "clock_pet", self.pet)
        if mode in PET_MODES and (not hasattr(canvas, "graph_pet_tiles") or canvas.graph_pet_source is not pet):
            canvas.graph_pet_tiles = pet_tiles(pet, True)
            canvas.graph_pet_source = pet
        image = graph_preview(mode, history, getattr(canvas, "graph_pet_tiles", None),
                              int(time.monotonic() * 1000), not self.model.reduced_motion if motion is None else motion,
                              offline, main=main)
        size = (canvas.unit(240), canvas.unit(240))
        if image.size != size:
            image = image.resize(size, image_tools()[0].Resampling.NEAREST)
        canvas.delete("all")
        canvas.usage_in_motion = False
        canvas.clock_photo = ImageTk.PhotoImage(image, master=canvas)
        canvas.create_image(0, 0, anchor="nw", image=canvas.clock_photo, tags="prism_graph")
        canvas.draw_reply_badge(snapshot[5], x=108)
        if main:
            draw_footer(canvas, snapshot, "main", offline=offline, queued=queued)

    def draw_sample_clock(self, canvas, options, activity, sleep, offline, graph="", default_graph="",
                          *, after_delay=None, view_mode=None, motion=None):
        state, mood = {"Idle": ("IDLE", "idle"), "Working": ("CODEX WORKING", "working"),
                       "Input needed": ("INPUT NEEDED", "attention")}[activity]
        self.set_preview_pet(canvas)
        if view_mode is not None:
            canvas.symbol_view = view_mode == "symbol"
        if motion is None:
            motion = not self.model.reduced_motion
        if after_delay is None:
            after_delay = options.placement == "idle"
        if after_delay:
            state, mood = "IDLE", "idle"
        mode = screen_mode(state, options.placement, canvas.symbol_view, after_delay, sleep, graph, default_graph)
        snapshot = (state, "N", 0, 0, int(state == "INPUT NEEDED"), 0)
        if mode in ("idle_graph", "default_graph"):
            main = mode == "default_graph"
            self.draw_graph(canvas, default_graph if main else graph, self.graph_history(), snapshot,
                            main=main, offline=offline, motion=motion)
            return
        clock = self.preview_clock_art(options, canvas) if mode in ("overlay", "main", "clock") else None
        if clock is None and mode in ("overlay", "main", "clock"):
            raise ValueError("Clock artwork unavailable")
        canvas.draw_prism(snapshot, mood, motion, {}, mode, clock, 0, 0, offline=offline)

    def open_brightness_schedule(self):
        window = tk.Toplevel(self.root)
        window.title('Prism brightness schedule')
        page = ScrollPane(window)
        content = ttk.Frame(page.canvas, padding=16)
        page.set_content(content)
        current = self.schedule_config or {}
        enabled = tk.BooleanVar(value=bool(current.get('enabled', False)))
        ttk.Checkbutton(content, text='Enable brightness schedule', variable=enabled).grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Label(content, text='Schedule mode').grid(row=1, column=0, sticky='w', pady=4)
        labels = {'fixed': 'Fixed times', 'solar': 'Sunrise / sunset'}
        mode = tk.StringVar(value=labels.get(current.get('mode', 'fixed'), labels['fixed']))
        ttk.Combobox(content, textvariable=mode, state='readonly', values=tuple(labels.values())).grid(row=1, column=1, sticky='ew', padx=(10, 0))
        iana_zones = time_zone_choices()
        cities = {name: place for name, place in LOCATION_PRESETS.items() if place.zone in iana_zones}
        zones = tuple(sorted((*iana_zones, *cities), key=str.casefold))
        zone_keys = {name.casefold(): name for name in zones}
        separators = str.maketrans({'/': ' ', '_': ' '})
        searchable_zones = [(name, 'utc zulu point' if name == 'UTC' else name.casefold().translate(separators))
                            for name in zones]
        saved_zone = current.get('zone', 'UTC')
        saved_city = cities.get(current.get('city'))
        zone_value = tk.StringVar(value=saved_city.city if saved_city and saved_city.zone == saved_zone else saved_zone)
        zone_picker = ttk.Combobox(content, textvariable=zone_value, values=zones, width=29)
        ttk.Label(content, text='Time zone or city').grid(row=2, column=0, sticky='w', pady=4)
        zone_picker.grid(row=2, column=1, sticky='ew', padx=(10, 0), pady=4)
        picker_help = 'Type a city or region. Press Down to choose.'
        zone_hint = tk.StringVar(value=picker_help if zones else 'Install IANA time-zone data to browse zones.')
        ttk.Label(content, textvariable=zone_hint, foreground=MUTED).grid(row=3, column=1, sticky='w', padx=(10, 0))

        def filter_zones(*_):
            words = zone_value.get().casefold().translate(separators).split()
            matches = tuple(name for name, search in searchable_zones if all(word in search for word in words))
            zone_picker.configure(values=matches)
            if zones:
                zone_hint.set(picker_help if matches else 'No matching time zones.')

        def reset_zone_choices(_=None):
            zone_picker.configure(values=zones)

        def choose_zone_with_enter(_):
            matches = zone_picker.cget('values')
            exact = zone_keys.get(zone_value.get().strip().casefold())
            if exact or len(matches) == 1:
                zone_picker.set(exact or matches[0])
                zone_picker.icursor('end')
                reset_zone_choices()
            return 'break'

        zone_value.trace_add('write', filter_zones)
        zone_picker.bind('<<ComboboxSelected>>', reset_zone_choices)
        zone_picker.bind('<Return>', choose_zone_with_enter)

        coordinates = ('latitude', 'longitude')
        has_saved_coordinates = all(key in current for key in coordinates)
        custom = tk.BooleanVar(value=current.get('manual_coordinates', has_saved_coordinates))
        coordinate_choice = ttk.Checkbutton(content, text='Use custom coordinates', variable=custom)
        coordinate_choice.grid(row=8, column=0, columnspan=2, sticky='w', pady=(6, 0))
        automatic = {key: tk.StringVar() for key in coordinates}
        location_hint = tk.StringVar()
        ttk.Label(content, textvariable=location_hint, foreground=MUTED, wraplength=440).grid(
            row=11, column=0, columnspan=2, sticky='w')
        definitions = ((4, 'Day brightness (0–100%)', 'day_level', 100),
                       (5, 'Night brightness (0–100%)', 'night_level', 20),
                       (6, 'Day starts (HH:MM)', 'day_start', '07:00'),
                       (7, 'Night starts (HH:MM)', 'night_start', '21:00'),
                       (9, 'Latitude (decimal degrees)', 'latitude', ''),
                       (10, 'Longitude (decimal degrees)', 'longitude', ''))
        fields, entries = {}, {}
        for row, title, key, default in definitions:
            value = default if key in coordinates and not custom.get() else current.get(key, default)
            variable = fields[key] = tk.StringVar(value=str(value))
            ttk.Label(content, text=title).grid(row=row, column=0, sticky='w', pady=4)
            entries[key] = ttk.Entry(content, textvariable=variable)
            entries[key].grid(row=row, column=1, sticky='ew', padx=(10, 0), pady=4)

        def selected_place():
            text = zone_value.get().strip()
            choice = zone_keys.get(text.casefold(), text)
            return choice, schedule_location(choice)

        def update_location(*_):
            choice, place = selected_place()
            for key in coordinates:
                automatic[key].set(str(round(getattr(place, key), 6)) if place else '')
            if mode.get() != labels['solar'] or custom.get():
                location_hint.set('')
            elif place:
                hint = f'Coordinates for {place.city}'
                location_hint.set(f'{hint} ({place.zone}).' if choice != place.zone else f'{hint}.')
            elif choice in zones:
                location_hint.set('This time zone has no city coordinates. Choose a city or use custom coordinates.')
            else:
                location_hint.set('')

        def update_mode(*_):
            solar = mode.get() == labels['solar']
            manual = custom.get()
            for key in ('day_start', 'night_start'):
                entries[key].configure(state='disabled' if solar else 'normal')
            coordinate_choice.configure(state='normal' if solar else 'disabled')
            update_location()
            for key in coordinates:
                if solar and manual and not fields[key].get():
                    fields[key].set(automatic[key].get())
                state = ('normal' if manual else 'readonly') if solar else 'disabled'
                entries[key].configure(state=state, textvariable=fields[key] if manual else automatic[key])

        zone_value.trace_add('write', update_location)
        custom.trace_add('write', update_mode)
        mode.trace_add('write', update_mode)
        update_mode()
        content.columnconfigure(1, weight=1)
        detail = tk.StringVar(value=self.schedule_error or 'Desk Buddy applies the schedule while it runs. USB brightness changes override it until the next transition or a schedule edit.')
        ttk.Label(content, textvariable=detail, wraplength=440).grid(row=12, column=0, columnspan=2, sticky='w', pady=(10, 0))

        def save():
            if not self.schedule_storage_ok:
                if not enabled.get():
                    self.clear_prism_schedule()
                    self.schedule = None
                    self.schedule_target_text = ''
                    detail.set('Disable request queued. Move the unreadable settings file aside before saving new settings.')
                else:
                    detail.set('The existing settings could not be read. Move the file aside before saving new settings.')
                return
            try:
                if enabled.get():
                    day = fields['day_level'].get().strip()
                    night = fields['night_level'].get().strip()
                    if not day.isascii() or not day.isdigit() or not night.isascii() or not night.isdigit():
                        raise ValueError('Brightness must be a whole number from 0 to 100.')
                    selected = 'solar' if mode.get() == labels['solar'] else 'fixed'
                    choice, place = selected_place()
                    zone = place.zone if place else choice
                    values = {**(self.schedule_config or {}), 'enabled': True, 'mode': selected,
                              'zone': zone, 'day_level': int(day), 'night_level': int(night),
                              'day_start': fields['day_start'].get().strip(), 'night_start': fields['night_start'].get().strip()}
                    values.pop('city', None)
                    if choice in cities:
                        values['city'] = choice
                    if selected == 'solar':
                        values['manual_coordinates'] = custom.get()
                        if custom.get():
                            try:
                                for key in coordinates:
                                    values[key] = float(fields[key].get().strip())
                            except ValueError as exc:
                                raise ValueError('Enter latitude and longitude as decimal degrees.') from exc
                        elif place:
                            values.update(latitude=place.latitude, longitude=place.longitude)
                        else:
                            raise ValueError('Choose a city with coordinates, or enable custom coordinates.')
                        comparable = ('mode', 'zone', 'latitude', 'longitude', 'day_level', 'night_level')
                        previous = self.schedule_config or {}
                        revision = previous.get('revision')
                        if (any(previous.get(key) != values[key] for key in comparable) or
                                not isinstance(revision, str) or len(revision) != 32 or
                                any(c not in '0123456789abcdef' for c in revision)):
                            values['revision'] = secrets.token_hex(16)
                    schedule = make_schedule(values)
                    if selected == 'solar':
                        schedule.target(datetime.now(timezone.utc))
                    config = write_schedule(self.schedule_path, values)
                    if choice != zone_value.get():
                        zone_picker.set(choice)
                        reset_zone_choices()
                else:
                    schedule = None
                    config = write_schedule(self.schedule_path, {**(self.schedule_config or {}), 'enabled': False})
                self.schedule, self.schedule_config = schedule, config
                self.schedule_error = ''
                self.schedule_target_text = ''
                self.schedule_last_check = 0.0
                if not schedule:
                    self.clear_prism_schedule()
                message = 'Saved.' if self.prism_links else 'Saved. Pair a prism to apply this schedule.'
                if schedule and selected == 'solar':
                    today = datetime.now(timezone.utc).astimezone(ZoneInfo(schedule.zone)).date()
                    rise, setting = schedule.events_on(today)
                    message += f' Today: sunrise {rise:%H:%M}, sunset {setting:%H:%M} ({schedule.zone}).'
                detail.set(message)
            except (ValueError, OSError, OverflowError) as exc:
                detail.set(str(exc))

        ttk.Button(content, text='Save', command=save).grid(row=13, column=0, sticky='w', pady=(12, 0))
        ttk.Button(content, text='Close', command=window.destroy).grid(row=13, column=1, sticky='e', pady=(12, 0))
        content.update_idletasks()
        fit_window(window, content.winfo_reqwidth() + px(20), content.winfo_reqheight() + px(8))

    def update_brightness_schedule(self):
        if not self.prism_links or not self.schedule:
            return
        now = time.monotonic()
        solar_paused = self.schedule_config and self.schedule_config.get('mode') == 'solar' and self.schedule_error
        if now - self.schedule_last_check < (60 if solar_paused else 1):
            return
        self.schedule_last_check = now
        try:
            _, level, slot = self.schedule.target(datetime.now(timezone.utc))
            if self.schedule_config and self.schedule_config.get('mode') == 'solar':
                # Opaque transition IDs avoid transmitting the event time or a
                # fingerprint derived from the user's private coordinates.
                revision = self.schedule_config.get('revision')
                if not isinstance(revision, str) or len(revision) != 32 or any(c not in '0123456789abcdef' for c in revision):
                    raise ValueError('Invalid local solar schedule revision.')
                slot = hmac.new(bytes.fromhex(revision), slot.encode('ascii'), hashlib.sha256).hexdigest()[:24]
            for link in self.shared_brightness_links():
                link.set_schedule(level, slot)
            self.schedule_target_text = f'Schedule target: {level}% (USB override may be active)'
            self.schedule_error = ''
        except (ValueError, OverflowError) as exc:
            if self.schedule_config and self.schedule_config.get('mode') == 'solar':
                self.schedule_target_text = ''
                reason = 'Astral is not installed' if str(exc).startswith('Sunrise/sunset scheduling needs Astral') else 'sunrise/sunset unavailable for this date'
                self.schedule_error = f'Solar schedule paused ({reason}); holding last brightness. Retrying in one minute.'
                return
            self.clear_prism_schedule()
            self.schedule = None
            self.schedule_target_text = ''
            self.schedule_error = f'Brightness schedule paused: {exc}'

    def shared_brightness_links(self):
        for identity, link in self.prism_links.items():
            if self.prism_devices[identity].settings.brightness is None:
                yield link

    def clear_prism_schedule(self):
        for link in self.shared_brightness_links():
            link.set_schedule(None, None, force_clear=True)

    def apply_pet(self, key):
        pet = self.library.select(key)
        self.selected_pet, self.pet = key, pet
        self.clock_payloads = {}
        if self.compact is not None:
            self.compact_buddy.pet = pet
            self.compact_buddy.symbol_pack = "robot" if pet is None else "diogenes"
        for preview in self.prism_previews.values():
            self.set_preview_pet(preview)
        self.update_pet_choices()
        self.render()

    def choose_pet(self, event=None):
        key = next((key for key, name in self.pet_entries.items() if name == self.pet_choice.get()), None)
        if key is None:
            return
        try:
            self.apply_pet(key)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.update_pet_choices()
            messagebox.showerror("Could not select pet", str(exc), parent=self.root)

    def import_pet(self):
        source = filedialog.askopenfilename(parent=self.root, title="Import a pet", filetypes=[("Pet PNG or appearance JSON", "*.png *.json"), ("All files", "*")])
        if not source:
            return
        name = simpledialog.askstring("Pet name", "Name this pet:", initialvalue=Path(source).stem, parent=self.root)
        if name is None:
            return
        try:
            key = self.library.import_pet(source, name)
            self.apply_pet(key)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.update_pet_choices()
            messagebox.showerror("Could not import pet", str(exc), parent=self.root)

    def delete_pet(self):
        key = self.selected_pet
        if key in (None, "robot", "diogenes"):
            return
        name = self.pet_entries.get(key, "this pet")
        if not messagebox.askyesno("Delete imported pet", f"Delete the local copy of {name}?\n\nThe original file and any online pet are not changed.", parent=self.root):
            return
        try:
            self.apply_pet(self.library.default())
            self.library.delete(key)
            self.update_pet_choices()
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.update_pet_choices()
            messagebox.showerror("Could not delete pet", str(exc), parent=self.root)

    def persist(self):
        snapshot = self.model.snapshot()
        if snapshot != self.last_persist and self.storage_ok:
            try:
                save_state(self.state_path, self.model, snapshot=snapshot)
                self.last_persist = snapshot
            except OSError as exc:
                self.message = f"Could not save Desk Buddy state. {exc}"
                self.footer.config(text=self.message, fg=AMBER)
        return self.last_persist == snapshot

    def start_timer(self):
        try:
            if not self.started:
                self.model.configure_timer(self.task.get(), float(self.minutes.get()),
                                           "up" if self.mode.get() == "Count up" else "down")
            self.model.start_timer()
            self.cancel_test_timer()
            self.started = True
            self.footer.config(text="Timer started.", fg=MUTED)
            self.changed()
        except (ValueError, OverflowError) as exc:
            self.footer.config(text=str(exc), fg=AMBER)

    def pause_timer(self):
        self.model.pause_timer()
        self.changed()

    def reset_timer(self):
        self.model.reset_timer()
        self.started = False
        self.footer.config(text="Timer reset. You can change its name, duration or mode.", fg=MUTED)
        self.changed()

    def quick_timer(self):
        if self.started or self.diagnostic_timer:
            return
        self.cancel_test_timer()
        timer = Model(self.model.clock, timer_clock=self.model.timer_clock)
        timer.configure_timer("Ten-second timer test", 10 / 60, "down")
        timer.start_timer()
        self.diagnostic_timer = timer
        self.render()

    def cancel_test_timer(self):
        self.diagnostic_timer = None
        self.model.acknowledge("demo:timer")

    def tick_test_timer(self):
        if self.diagnostic_timer and self.diagnostic_timer.tick():
            self.diagnostic_timer = None
            self.model.notify("demo:timer", "timer", "Time is up", "Ten-second timer test finished.", True)

    def simulate(self, status):
        sid = self.demo_session.get()
        previous = self.model.sessions.get(sid)
        turn = previous.turn if previous else 1
        if status == "working" and previous and previous.status != "working":
            turn += 1
        self.model.update_session(sid, sid, turn, status)
        self.changed()

    def name_alert(self):
        self.model.test_name()
        self.changed()

    def calendar_alert(self):
        self.model.test_calendar()
        self.changed()

    def open_google_calendar(self):
        if self.calendar_window is not None and self.calendar_window.winfo_exists():
            self.calendar_window.lift()
        else:
            self.calendar_window = open_calendar_window(self.root, self.calendar_sync)
        return self.calendar_window

    def update_calendar_notices(self, now):
        sync = self.calendar_sync
        for alert in self.model.alerts[:]:
            if alert.key.startswith("calendar:"):
                event = sync.delivered.get(alert.key.removeprefix("calendar:"))
                if event is not None and sync.notice_ended(event, now):
                    self.model.acknowledge(alert.key)
        for event in sync.tick(now):
            self.model.notify(f"calendar:{event.key}", "calendar", "Calendar event", event.title)

    def configure_comfyui(self):
        self.configure_local_watcher("ComfyUI", "comfyui", COMFYUI_DEFAULT_PORT, ComfyUIMonitor)

    def configure_lm_studio(self):
        self.configure_local_watcher("LM Studio", "lm_studio", LM_STUDIO_DEFAULT_PORT, LMStudioMonitor)

    def configure_local_watcher(self, name, key, default, monitor_type):
        setting, attribute = key + "_port", key + "_monitor"
        previous = getattr(self.model, setting)
        port = LocalWatcherDialog(self.root, name, previous, default).result
        if port is None or port == previous:
            return
        setattr(self.model, setting, port)
        if not self.persist():
            setattr(self.model, setting, previous)
            messagebox.showerror("Watcher unchanged", f"Could not save {name} settings.", parent=self.root)
            return
        monitor = getattr(self, attribute)
        if monitor:
            monitor.close()
        setattr(self, attribute, monitor_type(port) if port else None)
        self.render()

    def microphone_status(self):
        status = self.name_listener.status if self.name_listener else "Off"
        return f"Microphone: {status}"

    def open_name_alerts(self):
        if self.name_window and self.name_window.winfo_exists():
            self.name_window.lift()
            return self.name_window
        window = self.name_window = tk.Toplevel(self.root)
        window.title("Name alerts")
        page = ScrollPane(window)
        content = ttk.Frame(page.canvas, padding=16)
        page.set_content(content)
        content.columnconfigure(1, weight=1)
        settings = self.name_settings
        definitions = (
            ("Name or phrase", "name", settings.name),
            ("Decoy phrases (comma separated)", "decoys", ", ".join(settings.decoys)),
            ("Match confidence (0–100)", "confidence", str(settings.confidence)),
            ("Cooldown (seconds)", "cooldown", str(settings.cooldown)),
        )
        fields, entries = {}, []
        for row, (title, key, value) in enumerate(definitions):
            variable = fields[key] = tk.StringVar(value=value)
            ttk.Label(content, text=title).grid(row=row, column=0, sticky="w", pady=4)
            entry = ttk.Entry(content, textvariable=variable, width=29)
            entry.grid(row=row, column=1, sticky="ew", padx=(10, 0), pady=4)
            entries.append(entry)
        device = tk.StringVar(value=settings.device)
        ttk.Label(content, text="Microphone").grid(row=4, column=0, sticky="w", pady=4)
        picker = ttk.Combobox(content, textvariable=device, state="readonly")
        picker.grid(row=4, column=1, sticky="ew", padx=(10, 0), pady=4)
        feedback = tk.StringVar()
        status = tk.StringVar()
        ttk.Label(content, textvariable=status, wraplength=px(420)).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(content, textvariable=feedback, wraplength=px(420)).grid(
            row=6, column=0, columnspan=2, sticky="w")

        def reload_inputs():
            try:
                options = input_devices()
            except Exception:
                options = {DEFAULT_MICROPHONE: None}
            picker.configure(values=tuple(dict.fromkeys((*options, device.get()))))

        picker.configure(postcommand=reload_inputs)

        def save(start=False):
            if self.name_listener and self.name_listener.worker.is_alive():
                return
            if not self.name_storage_ok:
                feedback.set("Move the unreadable name alert settings file aside before saving.")
                return
            try:
                choice = NameAlertSettings(
                    name=fields["name"].get().strip(),
                    decoys=tuple(part.strip() for part in fields["decoys"].get().split(",") if part.strip()),
                    device=device.get(),
                    confidence=int(fields["confidence"].get()), cooldown=int(fields["cooldown"].get()),
                )
                if start and not choice.name:
                    raise ValueError("Enter the name or phrase you want to detect.")
                choice.save(self.name_path)
            except (OSError, ValueError) as exc:
                feedback.set(str(exc))
                return
            self.name_settings = choice
            feedback.set("Settings saved.")
            if start:
                self.name_listener = NameListener(choice, data_root() / ".local" / NAME_MODEL)
                feedback.set("")

        def pause():
            if self.name_listener:
                self.name_listener.stop()

        buttons = ttk.Frame(content)
        buttons.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        start_button = ttk.Button(buttons, text="Start listening", command=lambda: save(start=True))
        start_button.pack(side="left")
        pause_button = ttk.Button(buttons, text="Pause", command=pause)
        pause_button.pack(side="left", padx=(6, 0))
        save_button = ttk.Button(buttons, text="Save settings", command=save)
        save_button.pack(side="left", padx=(6, 0))
        def close():
            window.after_cancel(refresh_timer)
            window.destroy()

        ttk.Button(buttons, text="Close", command=close).pack(side="right")

        def refresh_controls():
            nonlocal refresh_timer
            active = self.name_listener is not None and self.name_listener.worker.is_alive()
            status.set(self.microphone_status())
            can_pause = active and not self.name_listener.stopping.is_set()
            pause_button.configure(state="normal" if can_pause else "disabled")
            for control in (*entries, start_button, save_button):
                control.configure(state="disabled" if active else "normal")
            picker.configure(state="disabled" if active else "readonly")
            refresh_timer = window.after(200, refresh_controls)

        refresh_timer = None
        refresh_controls()
        window.protocol("WM_DELETE_WINDOW", close)
        content.update_idletasks()
        fit_window(window, content.winfo_reqwidth() + px(20), content.winfo_reqheight() + px(8))
        return window

    def reset_test_signals(self):
        self.sample_rooms = {}
        self.slide_preview = False
        self.diagnostic_timer = None
        self.usage_preview = None
        self.connection_preview = None
        self.load_preview = None
        self.test_usage_transition = UsageTransition()
        self.model.clear_simulations()

    def clear_simulations(self):
        self.reset_test_signals()
        self.changed()

    def cycle_usage_test(self):
        if self.usage_preview is None:
            self.usage_preview = UsageReading("near", remaining=8, simulated=True)
        elif self.usage_preview.level == "near":
            self.usage_preview = UsageReading("exhausted", simulated=True)
        elif self.usage_preview.level == "exhausted":
            self.usage_preview = UsageReading("ok", simulated=True, available=True)
        else:
            self.usage_preview = None
            self.test_usage_transition = UsageTransition()
        self.render()

    def cycle_connection_test(self):
        phases = {None: "network", "network": "service", "service": None}
        self.connection_preview = phases[self.connection_preview]
        self.render()

    def cycle_load_test(self):
        phases = (None, CPU_BUSY, CORE_BUSY, GPU_BUSY, CPU_BUSY | GPU_BUSY)
        self.load_preview = phases[(phases.index(self.load_preview) + 1) % len(phases)]
        self.render()

    def change_motion(self):
        self.model.reduced_motion = not self.motion.get()
        self.changed()

    def change_prism_pulses(self):
        self.model.prism_pulses = self.prism_pulses.get()
        self.changed()

    def update_quiet_hours_label(self):
        hours = self.model.quiet_hours
        summary = f"{hours.start}–{hours.end}" if hours.enabled else "Off"
        self.quiet_hours_button.config(text=f"Quiet hours · {summary}…")

    def open_quiet_hours(self):
        if self.quiet_hours_window is not None and self.quiet_hours_window.winfo_exists():
            self.quiet_hours_window.lift()
            return
        window = self.quiet_hours_window = tk.Toplevel(self.root)
        window.title("Quiet hours")
        window.transient(self.root)
        page = ScrollPane(window)
        content = ttk.Frame(page.canvas, padding=16)
        page.set_content(content)
        hours = self.model.quiet_hours
        enabled = tk.BooleanVar(window, hours.enabled)
        start = tk.StringVar(window, hours.start)
        end = tk.StringVar(window, hours.end)
        name = tk.BooleanVar(window, hours.allow_name_pulses)
        error = tk.StringVar(window)
        ttk.Label(content, text="Use local time (24-hour HH:MM). Alerts stay visible during quiet hours.",
                  wraplength=310).pack(anchor="w", pady=(0, 8))
        ttk.Checkbutton(content, text="Enable quiet hours", variable=enabled).pack(anchor="w")
        for title, value in (("Start", start), ("End", end)):
            row = ttk.Frame(content)
            row.pack(fill="x", pady=(6, 0))
            ttk.Label(row, text=title, width=7).pack(side="left")
            ttk.Entry(row, width=8, textvariable=value).pack(side="left")
        ttk.Checkbutton(content, text="Allow name-alert pulses during quiet hours",
                        variable=name).pack(anchor="w", pady=(8, 0))
        ttk.Label(content, textvariable=error, wraplength=310).pack(anchor="w", pady=(6, 0))

        def save():
            try:
                options = QuietHours(enabled.get(), start.get().strip(), end.get().strip(), name.get())
            except ValueError as exc:
                error.set(str(exc))
                return
            previous = self.model.quiet_hours
            self.model.quiet_hours = options
            if not self.persist():
                self.model.quiet_hours = previous
                error.set("Could not save quiet hours.")
                return
            self.update_quiet_hours_label()
            self.render()
            window.destroy()

        controls = ttk.Frame(content)
        controls.pack(anchor="e", pady=(8, 0))
        ttk.Button(controls, text="Save", command=save).pack(side="left")
        ttk.Button(controls, text="Cancel", command=window.destroy).pack(side="left", padx=(6, 0))
        window.bind("<Escape>", lambda event: window.destroy())
        window.bind("<Return>", lambda event: save())
        content.update_idletasks()
        fit_window(window, content.winfo_reqwidth() + px(20), content.winfo_reqheight() + px(8))

    def acknowledge(self, event=None):
        if self.foreground_key is not None:
            self.model.acknowledge(self.foreground_key)
            self.changed()

    def dismiss_all(self):
        if self.model.dismiss_all():
            self.changed()

    def open_reply_badge(self, event):
        badge = event.widget.bbox("finished_replies")
        if badge and badge[0] <= event.x < badge[2] and badge[1] <= event.y < badge[3]:
            self.open_alert_queue(event, focus_replies=True)
            return True
        return False

    def open_alert_queue(self, event=None, *, focus_replies=False, parent=None):
        if self.queue_window is not None:
            self.queue_window.lift()
            self.queue_list.focus_set()
            if focus_replies:
                self.focus_badged_reply()
            return
        if parent is None:
            parent = event.widget.winfo_toplevel() if event is not None else self.root
        window = self.queue_window = tk.Toplevel(parent)
        window.title("Alert queue")
        window.transient(parent)
        layout = ttk.Frame(window, padding=px(12))
        layout.pack(fill="both", expand=True)
        layout.columnconfigure(0, weight=1)
        layout.rowconfigure(1, weight=1)
        self.queue_title = ttk.Label(layout)
        self.queue_title.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, px(5)))
        self.queue_list = tk.Listbox(layout, height=7, exportselection=False, font=(FONT, 11))
        self.queue_list.grid(row=1, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(layout, orient="vertical", command=self.queue_list.yview)
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.queue_list.config(yscrollcommand=scrollbar.set)
        self.queue_entries = None

        def dismiss(event=None):
            selected = self.selected_queue_entry()
            if selected and selected.notice_key:
                self.model.acknowledge(selected.notice_key)
                self.changed()

        def resolve():
            selected = self.selected_queue_entry()
            if selected and selected.test_session and self.model.resolve_test_input(selected.test_session):
                self.changed()

        def close():
            window.destroy()

        actions = ttk.Frame(layout)
        actions.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(px(8), 0))
        self.queue_ack = ttk.Button(actions, text="Acknowledge notice", command=dismiss)
        self.queue_ack.pack(side="left")
        self.queue_resolve = ttk.Button(actions, text="Resolve test input", command=resolve)
        self.queue_resolve.pack(side="left", padx=px(6))
        self.queue_dismiss = ttk.Button(actions, text="Dismiss all", command=self.dismiss_all)
        self.queue_dismiss.pack(side="left", padx=(0, px(6)))
        ttk.Button(actions, text="Close", command=close).pack(side="right")
        self.queue_list.bind("<<ListboxSelect>>", lambda _: self.sync_queue_actions())
        self.queue_list.bind("<Return>", dismiss)
        window.bind("<Escape>", lambda event: close())
        window.protocol("WM_DELETE_WINDOW", close)
        window.bind("<Destroy>", lambda event: setattr(self, "queue_window", None) if event.widget == window else None)
        self.sync_alert_queue(self.model.attention())
        if focus_replies:
            self.focus_badged_reply()
        layout.update_idletasks()
        fit_window(window, max(px(475), layout.winfo_reqwidth()), layout.winfo_reqheight())
        self.queue_list.focus_set()

    def selected_queue_entry(self):
        selection = self.queue_list.curselection()
        return self.queue_entries[selection[0]] if selection and self.queue_entries else None

    def sync_queue_actions(self):
        selected = self.selected_queue_entry()
        self.queue_ack.config(state="normal" if selected and selected.notice_key and selected.dismissible else "disabled")
        self.queue_resolve.config(state="normal" if selected and selected.test_session else "disabled")
        self.queue_dismiss.config(state=self.dismiss_button.cget("state"))

    def select_queue_entry(self, index):
        self.queue_list.selection_clear(0, "end")
        self.queue_list.selection_set(index)
        self.queue_list.activate(index)
        self.queue_list.see(index)
        self.sync_queue_actions()

    def focus_badged_reply(self):
        for i, entry in enumerate(self.queue_entries):
            if entry.in_badge:
                self.select_queue_entry(i)
                return

    def sync_alert_queue(self, attention):
        if self.queue_window is None:
            return
        waiting = self.model.waiting_test_inputs()
        badge_keys = {alert.key for alert in attention.parked}
        entries = []
        current = attention.foreground
        visible_first = ([current] if current else []) + [
            alert for alert in attention.pending if alert is not current
        ]
        for alert in visible_first:
            in_badge = alert.key in badge_keys
            location = "On screen" if alert is current else "Green badge" if in_badge else "Queued"
            timestamp = datetime.fromtimestamp(alert.created).strftime("%H:%M:%S")
            session = self.model.sessions.get(alert.session_id)
            title = ("Test · " if alert.simulated else "") + alert.title
            if alert.kind == "input" and not alert.simulated:
                title = "Codex question" if alert.dismissible else "Codex approval"
            if session is not None:
                title += f" · {session.label}"
            test_session = None
            if alert.kind == "input" and alert.simulated and alert.session_id in waiting:
                test_session = alert.session_id
                waiting.pop(test_session)
            entries.append(AlertQueueEntry(f"{location} · {title} · {timestamp}",
                                           alert.key, test_session, in_badge, alert.dismissible))
        for key, session in waiting.items():
            entries.append(AlertQueueEntry(f"Waiting after dismissal · Test · {SESSION_LABELS[session.status]}"
                                           f" · {session.label}", test_session=key))
        if entries == self.queue_entries:
            return
        selected = self.selected_queue_entry()
        indices = self.queue_list.curselection()
        index = indices[0] if indices else 0
        self.queue_entries = entries
        self.queue_list.delete(0, "end")
        for entry in entries:
            self.queue_list.insert("end", entry.text)
        self.queue_title.config(text="Select a notice or waiting test request." if entries else "The alert queue is empty.")
        if entries:
            index = next((i for i, entry in enumerate(entries) if selected and entry.identity == selected.identity),
                         min(index, len(entries) - 1))
            self.select_queue_entry(index)
        else:
            self.sync_queue_actions()

    def changed(self):
        self.last_render = None
        self.persist()
        self.render()

    def preview_next(self):
        # Step through the artwork without changing any device's dwell time.
        self.slide_preview = True
        for key in self.prism_previews:
            if key not in self.sample_rooms:
                self.sample_rooms[key] = deepcopy(self.playback[key])
            self.sample_rooms[key].rotation.advance()
        self.render()

    def route_prisms(self, preview, live, queued_jobs, preview_model, live_model):
        target = self.diagnostic_target
        now = time.monotonic()
        testing = (preview != live or preview_model.alerts != live_model.alerts
                   or preview_model.sessions != live_model.sessions or self.usage_preview is not None
                   or self.connection_preview is not None or self.load_preview is not None)
        if target != "desktop" or not self.model.carousel.enabled or (
                self.prism_devices and all(d.settings.default is not None for d in self.prism_devices.values())):
            self.slide_preview = False
        sampling = target == "desktop" and (testing or self.slide_preview)
        if not sampling:
            self.sample_rooms.clear()
        actual, tiles = {}, {}
        for key in self.prism_devices or (None,):
            device = self.prism_devices.get(key)
            prefs = device.settings if device else PrismSettings()
            rules = device.routing if device else Routing()
            link = self.prism_links.get(key)
            playback = self.playback.setdefault(key, RoomPlayback())
            send_test = target is None or key == target
            model, feed = (preview_model, preview) if send_test else (live_model, live)
            actual[key] = playback.frame(prefs, rules, self.view_mode, model, feed, queued_jobs, now,
                                         disconnected=bool(link and link.status.startswith("Disconnected")))
            if sampling:
                if key not in self.sample_rooms:
                    self.sample_rooms[key] = deepcopy(playback)
                tiles[key] = self.sample_rooms[key].frame(prefs, rules, self.view_mode, preview_model,
                                                          preview, queued_jobs, now, manual=self.slide_preview)
            else:
                tiles[key] = actual[key]
        rooms = {k: frame.layout for k, frame in actual.items()}
        graphs = any(any(f.layout.graphs) for f in (*actual.values(), *tiles.values()))
        history = self.graph_history() if graphs else None
        if self.prism_links:
            self.sync_prism_displays(rooms, history, actual)
            for key, link in self.prism_links.items():
                output = actual[key].output
                output.feed.send(link, min(MAX_QUEUED_JOBS, output.queued))
        return rooms, tiles, history, testing

    def draw_tiles(self, tiles, history, testing):
        target = self.diagnostic_target
        selected = self.selected_prism()
        preview_only = target == "desktop"
        destination = ("Desktop only" if preview_only else
                       self.prism_devices[target].name if target else "All prisms")
        prefix = "Testing" if testing else "Slide preview" if self.slide_preview else "Test target"
        self.diagnostic_title.config(text=f"{prefix} · {destination}", fg=MUTED if preview_only else AMBER)
        can_step = preview_only and any(frame.slide is not None for frame in tiles.values())
        self.next_slide.config(state="normal" if can_step else "disabled")
        self.clear_tests.config(state="normal" if testing or self.slide_preview else "disabled")
        for key, frame in tiles.items():
            tile = self.tile_widgets[key]
            highlight = self.active_section == "prism" and selected and selected.id == key
            tile.frame.config(highlightbackground=MINT if highlight else EDGE)
            link = self.prism_links.get(key)
            status = link.status if link else "Not paired"
            if status.startswith("Disconnected"):
                status = "Disconnected"
            sample = (testing and target in (None, "desktop", key)) or (self.slide_preview and frame.slide is not None)
            tile.connection.config(text=("Test · " if sample else "") + status,
                              fg=AMBER if sample else MINT if status == "Connected" else MUTED)
            mode = self.draw_room(self.prism_previews[key], frame, history)
            room = frame.layout
            if mode in ("default_graph", "idle_graph"):
                title = DEFAULT_DISPLAYS[room.default if mode == "default_graph" else room.idle]
            elif mode in ("clock", "main"):
                title = "Clock"
            elif mode == "overlay":
                title = "Clock + symbol"
            elif mode == "blank":
                title = "Screen off"
            else:
                title = room.view.title()
            tile.layout.config(text=title)
            if frame.output.feed.snapshot[0] not in ORDINARY and not frame.usage_parked:
                caption = "Status override"
            elif frame.idle_due:
                caption = "After idle delay"
            elif frame.slide is not None:
                caption = f"Carousel · {frame.slide+1} of {len(self.model.carousel.views)}"
            else:
                caption = "Fixed layout"
            tile.detail.config(text=caption)

    def render(self):
        codex = self.usage_monitor.snapshot if self.usage_monitor else UsageProbe()
        comfyui = self.model.comfyui = self.comfyui_monitor.snapshot if self.comfyui_monitor else None
        queued_jobs = comfyui.queued if comfyui else 0
        self.tick_test_timer()
        live, preview = activity(
            self.model, codex, self.network_monitor.internet,
            self.lm_studio_monitor.status if self.lm_studio_monitor else None,
            self.live_usage_transition, self.test_usage_transition,
            self.usage_preview, self.connection_preview, self.diagnostic_timer)
        issue = preview.connection_issue
        working = bool(preview.counts()[0] or preview.timer.running)
        t = self.model.timer
        attention = self.model.attention()
        value = self.model.timer_reading()
        shown = value if self.started else self.preview_value()
        self.clock_label.config(text=clock_text(shown))
        if self.timer_expanded != self.started:
            self.timer_expanded = self.started
            for widget in (self.clock_label, self.progress, self.timer_caption, self.reset_button):
                widget.grid() if self.started else widget.grid_remove()
            for widget in (self.timer_summary, self.timer_edit):
                widget.grid_remove() if self.started else widget.grid()
            if self.started:
                self.timer_editor.grid_remove()
                self.timer_edit.config(text="Edit timer…")
        if not self.started:
            self.timer_summary.config(text=f"{self.minutes.get().strip()} min · {self.mode.get()}")
        fraction = value / t.duration if t.mode == "down" else min(1, value / t.duration)
        self.progress["value"] = fraction if self.started else (1 if self.mode.get() == "Countdown" else 0)
        if t.finished:
            caption = "Finished · reset to start another timer"
        elif self.started:
            caption = ("Running" if t.running else "Paused") + (" · time remaining" if t.mode == "down" else " · elapsed time; no automatic stop")
        else:
            caption = "Time remaining" if self.mode.get() == "Countdown" else "Elapsed time · duration sets the bar's reference"
        self.timer_caption.config(text=f"{t.label} · {caption}" if self.started else caption)
        self.start_button.config(text="Pause" if t.running else ("Resume" if self.started and not t.finished else "Start"),
                                 state="disabled" if t.finished else "normal")
        test_seconds = math.ceil(self.diagnostic_timer.timer_reading()) if self.diagnostic_timer else 0
        self.quick_button.config(state="disabled" if self.started or self.diagnostic_timer else "normal",
                                 text=f"Test · {test_seconds}s" if self.diagnostic_timer else "10 sec test")
        for widget in (self.task_entry, self.minute_entry):
            widget.config(state="disabled" if self.started else "normal")
        self.mode_select.config(state="disabled" if self.started else "readonly")
        mood = preview.mood(attention)
        actual_load = self.load_monitor.flags
        load_flags = actual_load if self.load_preview is None else self.load_preview
        low_usage = preview.codex_usage is not None and preview.codex_usage.level == "near"
        test_feed = Feed.capture(preview, self.started or bool(self.diagnostic_timer), attention,
                                 preview.timer_reading() if self.diagnostic_timer else value, load_flags)
        live_feed = Feed.capture(live, self.started, live.attention(), value, actual_load)
        rooms, tiles, history, testing = self.route_prisms(
            test_feed, live_feed, queued_jobs, preview, live)
        snapshot = test_feed.snapshot
        state = snapshot[0]
        if self.prism_links:
            connected = sum(link.status == "Connected" for link in self.prism_links.values())
            self.prism_connection.config(text=f"{connected}/{len(self.prism_devices)} connected  ›",
                                         fg=TEXT if connected else MUTED)
        else:
            self.prism_connection.config(text="Pair a prism  ›", fg=MUTED)
        self.refresh_prism_list()
        selected = self.selected_prism()
        link = self.prism_links.get(selected.id) if selected else None
        extra = self.schedule_error or self.schedule_target_text
        lines = [self.prism_registry_error] if self.prism_registry_error else []
        self.room_heading.config(text=selected.name if selected else "Select a prism")
        if selected:
            display = "Custom display" if selected.settings.saved() else "Shared display"
            delivery = "Custom routing" if selected.routing != Routing() else "Mirroring"
            lines.append(f"{display} · {delivery}")
            if selected.settings.brightness is not None:
                extra = f"Fixed target: {selected.settings.brightness}% (USB override may be active)"
        if extra:
            lines.append(extra)
        if link:
            if link.service_supported is False:
                lines.append("Update firmware for service pets and outage badges.")
            if link.flash_supported is False:
                lines.append("Update firmware for all pulse patterns and offline timer rules.")
            timer_status = link.countdown_status()
            if timer_status:
                lines.append(timer_status)
            room = rooms[selected.id]
            if room.idle == "blank" and link.idle_sleep_supported is False:
                lines.append("Auto-sleep requires newer prism firmware.")
            if link.symbols_supported is False and (self.pet is None or
                    room.placement == "overlay" and self.model.idle_clock.face == "analog"):
                lines.append("Pet symbols and analog overlays require newer prism firmware.")
            elif self.pet is None and room.view == "character" and link.robot_supported is False:
                lines.append("Update this prism’s firmware to show Original robot in Character view.")
            clock_status = self.clock_error or link.clock_status
            if isinstance(clock_status, str) and clock_status:
                lines.append(clock_status)
            if self.graph_error:
                lines.append(self.graph_error)
            lines.extend(link.graph_status)
            lines = [line for line in lines if line]
            if link.name_label_supported is False:
                lines.append("The Name Alert label requires newer prism firmware.")
            if state in CLAUDE_STATES and link.claude_label_supported is False:
                lines.append("Claude Code labels require newer prism firmware.")
            if link.input_label_supported is False:
                lines.append("The Input needed label requires newer prism firmware.")
            if link.calendar_label_supported is False:
                lines.append("Calendar labels require newer prism firmware.")
            if self.model.codex_usage and self.model.codex_usage.label and link.usage_label_supported is False:
                lines.append("Codex usage labels require newer prism firmware.")
            if low_usage and link.low_usage_supported is False:
                lines.append("Red usage artwork requires newer prism firmware.")
            if room.motion and link.status_loop_supported is False:
                lines.append("Prism status loops require newer firmware.")
            if issue and link.connection_supported is False:
                lines.append("Connection artwork requires newer prism firmware.")
            if load_flags and link.load_supported is False:
                lines.append("CPU and GPU indicators require newer prism firmware.")
            if comfyui and link.comfyui_supported is False:
                lines.append("ComfyUI labels and queue count require newer prism firmware.")
        elif not lines:
            lines.append("Connect another prism to mirror this display." if self.prism_devices else "No prisms paired.")
        self.prism_status.config(text="\n".join(lines))
        queue = attention.pending
        current = attention.foreground
        self.foreground_key = current.key if current else None
        parked = attention.parked
        total = len(queue)
        pending = f"{total} pending alert" if total == 1 else f"{total} pending alerts"
        repeats = f"  (×{current.count})" if current and current.count > 1 else ""
        status = preview.status(attention)
        usage = self.model.codex_usage.label if self.model.codex_usage else ""
        connection_label = issue.label if issue else ""
        cpu = "CPU busy" if load_flags & CPU_BUSY else "One logical CPU busy" if load_flags & CORE_BUSY else ""
        hardware = " · ".join(part for part in (cpu, "GPU busy" if load_flags & GPU_BUSY else "") if part)
        comfyui_caption = ""
        if comfyui:
            if comfyui.reachable is True:
                comfyui_caption = f"ComfyUI · {comfyui.running} running · {queued_jobs} queued"
            elif comfyui.reachable is None:
                comfyui_caption = "Checking ComfyUI…"
        notes = tuple(dict.fromkeys(value for value in (connection_label, usage, hardware, comfyui_caption)
                                    if value and value != status))
        buddy_caption = "\n".join((status, *notes))
        if self.active_section in ("sources", "overview"):
            self.refresh_sources()
        signature = (mood, buddy_caption, self.foreground_key, len(parked), self.model.alert_rules.question_minutes,
                     tuple(self.model.counts()),
                     tuple((a.key, a.count) for a in queue),
                     tuple((k, v.turn, v.status) for k, v in self.model.sessions.items()))
        if signature != self.last_render:
            self.dismiss_button.config(state="normal" if any(alert.dismissible for alert in queue) else "disabled")
            self.buddy_status.config(text="\n".join((usage, *notes) if usage and usage == status else notes), fg=AMBER if usage or issue else TEXT)
            self.alert_count.config(text=pending)
            self.alert_caption = f"Alerts ({total})" if total else "Alerts"
            self.alert_nav.config(text=self.alert_caption if self.page.canvas.winfo_width() >= px(441) else "F6")
            working, waiting, replies = self.model.counts()
            self.counters.config(text=f"{working} working   ·   {waiting} need input   ·   {replies} unread")
            summaries = [f"{s.label}: {SESSION_LABELS[s.status]}" for s in self.model.sessions.values()]
            self.session_summary.config(text="\n".join(summaries) or "No active AI sessions.")
            if total > 1:
                by_kind = Counter(alert.kind for alert in queue)
                breakdown = "   ·   ".join(
                    f"{caption} {by_kind[kind]}"
                    for kind, caption in (("name", "Name"), ("timer", "Timer"), ("calendar", "Calendar"),
                                          ("input", "Input"), ("reply", "Reply"))
                    if by_kind[kind]
                )
            else:
                breakdown = ""
            if current:
                badge = "TEST · " if current.simulated else ""
                color = {"name": PINK, "input": AMBER, "calendar": AMBER}.get(current.kind, MINT)
                self.alert_title.config(text=badge + current.title + repeats, fg=color)
                self.alert_detail.config(text=current.detail)
                if not current.dismissible:
                    hint = "Resolve the pending request in Codex."
                    ack_label = "Open Codex to respond"
                elif current.notice_type == "question":
                    hint = f"Moves to the envelope after {self.model.alert_rules.question_minutes} min."
                    ack_label = "Dismiss  F5"
                    if not current.simulated:
                        self.alert_detail.config(text="Dismiss here or answer in Codex. Dismissing leaves the question open there.")
                elif current.kind == "reply":
                    hint = "This reply moves to the green badge after 15 seconds."
                    ack_label = "Got it  F5"
                else:
                    hint = "Stays here until you acknowledge it."
                    ack_label = "Dismiss  F5" if current.kind == "input" else "Got it  F5"
                self.queue_label.config(text=breakdown or hint)
                self.ack_button.config(text=ack_label, state="normal" if current.dismissible else "disabled")
                if not current.dismissible:
                    self.ack_button.pack_forget()
                    self.queue_label.config(text=hint)
            else:
                title = "All clear"
                if self.model.waiting_test_approval():
                    title = status
                elif any(a.kind == "input" for a in parked):
                    title = "Question pending" if len(parked) == 1 else f"{len(parked)} notices in the envelope"
                elif parked:
                    title = f"{len(parked)} finished {'reply' if len(parked) == 1 else 'replies'}"
                elif waiting:
                    title = "Test session waiting"
                self.alert_title.config(text=title, fg=TEXT)
                detail = "Alerts stay here until acknowledged."
                if parked:
                    detail = "Open Alert queue (F6) to review or dismiss notices."
                elif waiting:
                    detail = "Open Alert queue to resolve waiting test requests."
                self.alert_detail.config(text=detail)
                self.queue_label.config(text=breakdown)
                self.ack_button.config(state="disabled", text="Got it")
            if (not current or current.dismissible) and not self.ack_button.winfo_manager():
                self.ack_button.pack(side="left", before=self.queue_button, padx=(0, px(4)))
            self.last_render = signature
        artwork = {"low_usage": low_usage and state not in CLAUDE_STATES and (working or not self.model.comfyui_work),
                   "closed_working": self.model.usage_closed_working,
                   "connection": issue if mood == "connection" else None}
        self.draw_tiles(tiles, history, testing)
        self.sync_alert_queue(attention)
        if self.compact is not None:
            self.compact_buddy.pet = self.activity_art(test_feed.pet)
            self.compact_buddy.symbol_pack = "robot" if self.compact_buddy.pet is None else "diogenes"
            self.compact_buddy.draw(mood, not self.model.reduced_motion, **artwork)
            self.compact_buddy.draw_reply_badge(len(parked))
            self.compact_buddy.draw_queued_jobs(queued_jobs)
            self.compact_buddy.draw_load_badges(load_flags)
            self.compact_buddy.draw_service_badge(test_feed.badges, queued_jobs)
            self.compact_status.config(text=status + repeats, fg=AMBER if status in (usage, connection_label) else TEXT)
            self.compact_clock.config(text=f"{clock_text(shown)}  ·  {self.task.get() if not self.started else t.label}")
            self.compact_progress["value"] = self.progress["value"]
            if current:
                source = "TEST ALERT" if current.simulated else "TIMER ALERT" if current.kind == "timer" else ""
            else:
                source = self.activity_status().split("\n")[0] if self.activity_receiver else "AI test signals only"
            badge = f"{pending} · {source}" if source else pending
            self.compact_badge.config(text="\n".join((badge, *notes)), fg=AMBER if notes else MUTED)
            self.compact_mic_status.config(text=self.microphone_status())
            self.compact_ack.config(state=self.ack_button.cget("state"),
                                    text=self.ack_button.cget("text"))
            self.compact_dismiss.config(state=self.dismiss_button.cget("state"))

    def draw_room(self, canvas, frame, history):
        layout, output = frame.layout, frame.output
        snapshot = output.feed.snapshot
        state = snapshot[0]
        model = output.model
        mood = model.mood(output.attention)
        art = {"low_usage": bool(model.codex_usage and model.codex_usage.level == "near"
                                 and state not in CLAUDE_STATES and (model.counts()[0]
                                 or model.timer.running or not model.comfyui_work)),
               "closed_working": model.usage_closed_working,
               "connection": model.connection_issue if mood == "connection" else None}
        graph, default_graph = layout.graphs
        options = replace(self.model.idle_clock, placement=layout.placement)
        self.set_preview_pet(canvas, output.feed.pet)
        canvas.symbol_view = layout.view == "symbol"
        mode = screen_mode(state, options.placement, canvas.symbol_view, frame.idle_due,
                           layout.idle == "blank", graph, default_graph)
        if mode in ("idle_graph", "default_graph"):
            main = mode == "default_graph"
            self.draw_graph(canvas, default_graph if main else graph, history, snapshot, main=main,
                            queued=output.queued, motion=layout.motion)
        else:
            clock = self.preview_clock_art(options, canvas) if mode in ("overlay", "main", "clock") else None
            if clock is None and mode in ("main", "clock", "overlay"):
                mode = "status"
            canvas.draw_prism(snapshot, mood, layout.motion, art, mode, clock, output.queued, output.feed.load, badges=output.feed.badges)
        if mode != "blank":
            canvas.draw_service_badge(output.feed.badges, output.queued)
        return mode

    def preview_value(self):
        try:
            value = float(self.minutes.get()) * 60
            return value if self.mode.get() == "Countdown" and math.isfinite(value) and 0 < value <= 86400 else 0
        except ValueError:
            return 0

    def open_compact(self):
        if self.compact is not None:
            self.compact.lift()
            return
        compact = self.compact = tk.Toplevel(self.root)
        compact.title("Desk Buddy — floating view")
        compact.configure(bg=BG)
        self.compact_badge = label(compact, size=10, color=MUTED, bold=True, padx=px(8), pady=px(6))
        self.compact_badge.pack(fill="x")
        self.compact_badge.bind("<Configure>", lambda event: event.widget.configure(
            wraplength=max(1, event.width - px(16))))
        page = ScrollPane(compact, background=BG, min_content_width=px(330))
        panel = tk.Frame(page.canvas, bg=BG, padx=15, pady=8)
        page.set_content(panel)
        compact.attributes("-topmost", True)
        compact.protocol("WM_DELETE_WINDOW", self.close_compact)
        compact.bind("<KeyRelease-F5>", self.acknowledge)
        compact.bind("<KeyRelease-F6>", self.open_alert_queue)
        compact.bind("<KeyRelease-F11>", lambda event: maximize_or_restore(compact))
        self.compact_buddy = Buddy(panel, self.pet)
        self.compact_buddy.bind("<Button-1>", self.open_reply_badge)
        self.compact_buddy.symbol_view = self.view_mode == 'symbol'
        self.compact_buddy.pack()
        self.compact_status = label(panel, size=13, bold=True, wraplength=290, height=2)
        self.compact_status.pack(fill="x", pady=(8, 3))
        self.compact_mic_status = label(panel, size=9, color=MUTED, wraplength=290)
        self.compact_mic_status.pack(fill="x")
        self.compact_clock = label(panel, size=11, wraplength=290, height=2)
        self.compact_clock.pack(fill="x")
        self.compact_progress = ttk.Progressbar(panel, style="Buddy.Horizontal.TProgressbar", maximum=1)
        self.compact_progress.pack(fill="x", pady=(5, 10))
        row = tk.Frame(panel, bg=BG)
        row.pack(fill="x")
        self.compact_ack = button(row, "Got it", self.acknowledge, True)
        self.compact_ack.pack(side="left")
        button(row, "Main window", self.show_main).pack(side="right")
        alerts = tk.Frame(panel, bg=BG)
        alerts.pack(fill="x", pady=(6, 0))
        button(alerts, "Alert queue  F6", lambda: self.open_alert_queue(parent=compact)).pack(side="left", fill="x", expand=True)
        self.compact_dismiss = button(alerts, "Dismiss all", self.dismiss_all)
        self.compact_dismiss.pack(side="right", fill="x", expand=True, padx=(6, 0))
        scale_layout(panel)
        compact.update_idletasks()
        fit_window(compact, px(350), max(px(440), panel.winfo_reqheight() + self.compact_badge.winfo_reqheight()),
                   min_width=270, min_height=160)
        self.render()

    def show_main(self):
        self.root.deiconify()
        self.root.lift()

    def toggle_startup(self):
        enabled = self.start_at_login.get()
        try:
            if enabled:
                load_tray_tools()
            set_startup_enabled(enabled, self.state_path)
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            self.start_at_login.set(not enabled)
            detail = ("Install the optional tray tools in the Desk Buddy setup guide."
                      if isinstance(exc, ImportError) else str(exc))
            messagebox.showerror("Could not change Windows sign-in startup", detail, parent=self.root)

    def hide_to_tray(self, *, login_deadline=None):
        if not self.running:
            return
        if self.tray is not None:
            if self.tray.ready.is_set():
                self.root.withdraw()
            return
        try:
            self.tray = WindowsTray()
        except TrayNotReadyError as exc:
            if login_deadline is not None and time.monotonic() < login_deadline:
                self.root.after(500, lambda: self.hide_to_tray(login_deadline=login_deadline))
                return
            detail = str(exc)
        except ImportError:
            detail = "Install the optional tray tools in the Desk Buddy setup guide."
        except (OSError, RuntimeError, ValueError):
            detail = "Windows could not open the Desk Buddy tray icon."
        else:
            tray = self.tray
            self.root.after(5000, lambda: self.check_tray_startup(tray))
            return
        if login_deadline is None:
            messagebox.showerror("Tray unavailable", detail, parent=self.root)
        else:
            self.show_main()
            self.footer.config(text=detail, fg=AMBER)

    def check_tray_startup(self, tray):
        if self.tray is tray and not tray.ready.is_set():
            self.tray = None
            tray.close()
            self.show_main()
            self.footer.config(text="The Windows tray icon did not start.", fg=AMBER)

    def close_compact(self):
        self.compact.destroy()
        self.compact = None

    def consume_prism_completions(self):
        finished = False
        for link in self.prism_links.values():
            if self.model.finish_countdown(link.take_finished_countdown()):
                finished = True
        return finished

    def refresh(self):
        if not self.running:
            return
        if self.tray:
            for action in self.tray.drain():
                if action == "ready":
                    self.root.withdraw()
                elif action == "open":
                    self.show_main()
                elif action == "quit":
                    self.close()
                    return
                elif action == "closed":
                    self.tray = None
                    self.show_main()
                    self.footer.config(text="The Windows tray icon closed.", fg=AMBER)
                    break
        if self.activation and self.activation():
            self.show_main()
        prism_finished = self.consume_prism_completions()
        if prism_finished or self.model.tick():
            self.persist()
        if self.activity_receiver:
            for event in self.activity_receiver.drain():
                self.activity_seen = True
                self.model.codex_event(*event)
        if self.claude_receiver:
            for event in self.claude_receiver.drain():
                self.claude_seen = True
                self.model.claude_event(*event)
        if self.desktop_activity:
            self.desktop_activity.working_turns = self.model.codex_working_turns()
        if self.name_listener and self.name_listener.take_hit():
            self.model.heard_name()
        if self.calendar_sync is not None:
            self.update_calendar_notices(datetime.now(timezone.utc))
        self.update_brightness_schedule()
        self.render()
        moving = any(p.usage_in_motion for p in self.prism_previews.values()) or (self.compact is not None and self.compact_buddy.usage_in_motion)
        self.root.after(35 if moving else 200, self.refresh)

    def close(self):
        self.model.tick()
        self.persist()
        self.running = False
        self.network_monitor.close()
        self.load_monitor.close()
        if self.comfyui_monitor:
            self.comfyui_monitor.close()
        if self.tray:
            self.tray.close()
        if self.lm_studio_monitor:
            self.lm_studio_monitor.close()
        self.stop_activity_receiver()
        if self.claude_receiver:
            self.claude_receiver.close()
        if self.name_listener:
            self.name_listener.stop()
            self.name_listener.worker.join(timeout=0.3)
        for link in self.prism_links.values():
            link.close()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description="Desk Buddy local desktop prototype")
    parser.add_argument("--state", type=Path, default=data_root() / ".local" / "state.json")
    parser.add_argument("--smoke-test", action="store_true", help="Render both windows and exit using temporary state")
    parser.add_argument("--start-in-tray", action="store_true", help="Start in the Windows notification area")
    appearance = parser.add_mutually_exclusive_group()
    appearance.add_argument("--pet-sheet", type=Path, help="Use a local exported Codex pet PNG (v1 or v2); does not modify the pet")
    appearance.add_argument("--pet-config", type=Path, help="Use a local appearance manifest with per-status pot treatments")
    appearance.add_argument("--default-buddy", action="store_true", help="Use the original robot instead of any project pet artwork")
    args = parser.parse_args()
    if args.start_in_tray and sys.platform != "win32":
        parser.error("--start-in-tray requires Windows")
    if args.default_buddy:
        args.pet_config = False
    if hasattr(ctypes, "windll"):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    if args.smoke_test:
        root = tk.Tk()
        with tempfile.TemporaryDirectory(prefix="deskbuddy-smoke-") as temp:
            app = App(root, Path(temp) / "state.json", args.pet_sheet, args.pet_config)
            app.name_alert()
            app.open_compact()
            root.after(300, app.close)
            root.mainloop()
        print("Both desktop windows rendered successfully.")
        return
    with desktop_instance(args.state.parent, activate=not args.start_in_tray) as activation:
        if activation is None:
            return
        root = tk.Tk()
        if args.start_in_tray:
            root.withdraw()
        try:
            app = App(root, args.state, args.pet_sheet, args.pet_config, activation=activation)
        except (ValueError, OSError) as exc:
            root.destroy()
            parser.error(str(exc))
        if args.start_in_tray:
            app.hide_to_tray(login_deadline=time.monotonic() + 10)
        root.mainloop()


if __name__ == "__main__":
    main()
