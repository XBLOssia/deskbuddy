"""Native desktop companion with optional local integrations."""

import argparse
from collections import Counter
import ctypes
from dataclasses import dataclass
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
from .model import MAX_IDLE_SLEEP_MINUTES, Model, SESSION_LABELS, load_state, save_state
from .codex_activity import ActivityReceiver, ActivityScope, parse_thread_reference
from .codex_approvals import ApprovalObserver
from .codex_desktop import DesktopActivity, recent_desktop_threads
from .codex_usage import UsageMonitor, UsageProbe, UsageReading, UsageTransition
from .connection_icons import draw_connection_icon
from .connectivity import NetworkMonitor, connection_issue
from .google_calendar import GoogleCalendarSync
from .name_listener import DEFAULT_MICROPHONE, NAME_MODEL, NameAlertSettings, NameListener, input_devices
from .pet_library import PetLibrary
from .paths import asset_root, data_root
from .schedule_settings import make_schedule, read_schedule, write_schedule
from .prism import PrismLink, countdown_snapshot, display_snapshot, load_pairing
from .prism_update_window import open_prism_update
from .prism_view import read_view, write_view
from .sprites import STATUS_LOOPS, PetAppearance, PetSpriteSheet, closing_frame, status_frame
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


class Buddy(tk.Canvas):
    """Original vector artwork at the target prism's 240-by-240 resolution."""

    def __init__(self, parent, pet=None):
        super().__init__(parent, width=px(240), height=px(240), bg="#0e2027", bd=0,
                         highlightthickness=1, highlightbackground=EDGE, takefocus=False)
        self.pet = pet
        self.symbol_view = False
        self.animation_key = None
        self.animation_start = 0
        self.usage_in_motion = False

    def draw_reply_badge(self, count):
        if not count:
            return
        self.create_rectangle(px(202), px(4), px(236), px(38),
                              fill=REPLY_GREEN, outline="", tags="finished_replies")
        if count > 1:
            self.create_text(px(219), px(21), text=str(count) if count < 100 else "99+",
                             font=(FONT, 11, "bold"), fill=BG, tags="finished_replies")

    def draw_load_badges(self, flags):
        cpu = "CPU" if flags & CPU_BUSY else "CPU 1" if flags & CORE_BUSY else ""
        for left, text in ((4, cpu), (186, "GPU" if flags & GPU_BUSY else "")):
            if not text:
                continue
            tags = ("load_badge", "cpu_load" if left == 4 else "gpu_load")
            self.create_rectangle(px(left + 3), px(214), px(left + 47), px(235),
                                  fill=BG, outline=AMBER, width=px(2), tags=tags)
            for pin in (220, 229):
                self.create_line(px(left), px(pin), px(left + 50), px(pin),
                                 fill=AMBER, tags=tags)
            self.create_rectangle(px(left + 5), px(216), px(left + 45), px(233), fill=BG, outline=BG, tags=tags)
            self.create_text(px(left + 25), px(224), text=text, font=(FONT, 9, "bold"), fill=AMBER, tags=tags)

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
            draw_connection_icon(self, connection.icon, px(240))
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
            draw_symbol(self, look, size=px(240), frame=frame)
            return
        dx, dy = STATUS_LOOPS[mood][2:] if loop_frame else (0, 0)
        sign_step = closing_frame(elapsed, 6) if animate else 5
        if self.pet is not None:
            if usage_scene and isinstance(self.pet, PetAppearance) and look not in self.pet.skins:
                look = "exhausted"
            custom_skin = isinstance(self.pet, PetAppearance) and look in self.pet.skins
            needs_sign = mood == "exhausted" and not custom_skin
            frames = self.pet.frames(look if custom_skin else ("idle" if usage_scene else mood), px(216))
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
            self.create_image(px(120 + dx if bundled else 120), px(120 + dy if bundled else 120), image=frames[frame])
            # Status decoration belongs to this app, not to the pet's skin/face.
            tint = {"idle": MINT, "working": BLUE, "attention": AMBER,
                    "name": PINK, "done": MINT, "exhausted": AMBER, "recovery": MINT}[mood]
            self.create_rectangle(px(3), px(3), px(237), px(237), outline=tint, width=px(2))
            if needs_sign:
                self.draw_closed_sign(sign_step)
            return
        offset = dy
        tint = {"idle": MINT, "working": BLUE, "attention": AMBER,
                "name": PINK, "done": MINT, "exhausted": AMBER, "recovery": MINT}[mood]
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
        self.create_text(120, 223, text="DESK BUDDY", fill="#7eaca9", font=(FONT, 8, "bold"))
        self.scale("all", 0, 0, UI_SCALE, UI_SCALE)
        # Canvas coordinates scale, but line widths are separate pixel values.
        if UI_SCALE != 1:
            for item in self.find_all():
                if "width" in self.itemconfigure(item) and self.type(item) != "text":
                    self.itemconfigure(item, width=px(float(self.itemcget(item, "width"))))
        if mood == "exhausted":
            self.usage_in_motion = animate and sign_step < 5
            self.draw_closed_sign(sign_step)

    def draw_closed_sign(self, step):
        y = 48 + min(step, 5) * 18
        self.create_rectangle(px(66), px(y), px(174), px(y + 30), fill=BG, outline=AMBER, width=px(2))
        self.create_text(px(120), px(y + 15), fill=AMBER, text="CLOSED", font=(FONT, 13, "bold"))


class App:
    def __init__(self, root, state_path, pet_sheet=None, pet_config=None):
        global UI_SCALE
        UI_SCALE = max(1.0, round(root.winfo_fpixels("1i") / 96 * 4) / 4)
        self.root, self.state_path = root, Path(state_path)
        self.message = "Changes to the timer are saved on this PC."
        bundled = asset_root() / "assets" / "pets" / "diogenes" / "appearance.json"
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
        self.name_window = None
        self.calendar_window = None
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
        pairing = load_pairing(self.state_path.parent / "prism.json")
        self.prism = PrismLink(*pairing) if pairing else None
        if self.prism:
            self.prism.set_alert_pulses(self.model.prism_pulses)
            self.prism.set_idle_sleep(self.model.prism_idle_minutes if self.model.prism_idle_sleep else 0)
        self.view_path = self.state_path.parent / 'prism_view.json'
        self.view_storage_ok = True
        try:
            saved_view = read_view(self.view_path)
        except (ValueError, OSError, TypeError) as exc:
            saved_view = None
            self.view_storage_ok = False
            self.message = f'Prism view settings could not load; original retained. ({exc})'
        self.view_mode = saved_view or 'character'
        if self.prism and saved_view:
            self.prism.set_display_mode(saved_view)
        if self.prism and self.schedule_config and not self.schedule_config['enabled']:
            self.prism.set_schedule(None, None, force_clear=True)
        self.started = self.model.timer.finished or self.model.timer.running or (
            self.model.timer.value != (self.model.timer.duration if self.model.timer.mode == "down" else 0))
        root.title("Desk Buddy — desktop prototype")
        root.configure(bg=BG)
        fit_window(root, px(1080), px(730), min_width=390, min_height=200)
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
        self.root.option_add("*TCombobox*Listbox.background", BG)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)

    def card(self, parent, **grid):
        f = tk.Frame(parent, bg=CARD, padx=20, pady=12,
                     highlightthickness=1, highlightbackground=EDGE)
        f.grid(**grid)
        return f

    def build(self):
        page = ScrollPane(self.root, background=BG, min_content_width=px(425))
        shell = tk.Frame(page.canvas, bg=BG, padx=16, pady=12)
        page.set_content(shell)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(1, weight=1)
        header = tk.Frame(shell, bg=BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 15))
        label(header, "Desk Buddy", 18, bold=True).pack(side="left")
        button(header, "Floating view  Ctrl+M", self.open_compact).pack(side="right")

        body = tk.Frame(shell, bg=BG)
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=0, minsize=px(310))
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        left = self.card(body, row=0, column=0, sticky="nsew", padx=(0, 14))
        label(left, "YOUR DESK BUDDY", 10, MINT, True).pack(anchor="w")
        label(left, "Desktop preview · 240 × 240", 10, MUTED).pack(anchor="w", pady=(3, 16))
        self.buddy = Buddy(left, self.pet)
        self.buddy.bind("<Button-1>", self.open_reply_badge)
        self.buddy.symbol_view = self.view_mode == 'symbol'
        self.buddy.pack()
        label(left, "PRISM VIEW", 10, MINT, True).pack(anchor="w", pady=(12, 3))
        self.view_choice = tk.StringVar(value='Symbol' if self.view_mode == 'symbol' else 'Character')
        self.view_select = ttk.Combobox(left, textvariable=self.view_choice,
                                       values=('Character', 'Symbol'), state='readonly', width=24)
        self.view_select.pack(fill='x')
        self.view_select.bind('<<ComboboxSelected>>', self.choose_view)
        label(left, 'Prism output uses bundled Diogenes artwork.', 9, MUTED, wraplength=265, justify='left').pack(anchor='w', pady=(3, 0))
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
        self.buddy_status = label(left, size=14, bold=True, wraplength=265, justify="center")
        self.buddy_status.pack(fill="x", pady=(16, 10))
        self.counters = label(left, size=10, color=MUTED, wraplength=260, justify="center")
        self.counters.pack(fill="x")
        self.session_summary = label(left, size=10, color=MUTED, justify="left", wraplength=265)
        self.session_summary.pack(fill="x", pady=(15, 0))
        self.prism_status = label(left, size=10, color=MUTED, justify="left", wraplength=265)
        self.prism_status.pack(fill="x", pady=(8, 0))
        button(left, "Prism setup…", self.open_prism_setup, padx=8).pack(anchor="w", pady=(8, 0))
        button(left, "Brightness schedule…", self.open_brightness_schedule, padx=8).pack(anchor="w", pady=(5, 0))
        button(left, "Prism sleep…", self.open_prism_sleep, padx=8).pack(anchor="w", pady=(5, 0))
        self.prism_pulses = tk.BooleanVar(value=self.model.prism_pulses)
        tk.Checkbutton(left, text="Pulse prism on priority alerts", variable=self.prism_pulses,
                       command=self.change_prism_pulses, bg=CARD, fg=TEXT,
                       selectcolor=BG, activebackground=CARD, activeforeground=TEXT,
                       font=(FONT, 10), takefocus=True).pack(anchor="w", pady=(5, 0))
        self.activity_label = label(left, size=10, color=MUTED, justify="left", wraplength=265)
        self.activity_label.pack(anchor="w", pady=(8, 0))
        button(left, "Name alerts…", self.open_name_alerts, padx=8).pack(anchor="w", pady=(5, 0))
        self.microphone_label = label(left, size=10, color=MUTED, justify="left", wraplength=265)
        self.microphone_label.pack(anchor="w", pady=(3, 0))

        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        timer = self.card(right, row=0, column=0, sticky="ew", pady=(0, 14))
        timer.columnconfigure(0, weight=1)
        label(timer, "MAKE TIME VISIBLE", 10, MINT, True).grid(row=0, column=0, sticky="w")
        self.task = tk.StringVar(value=self.model.timer.label)
        self.task_entry = tk.Entry(timer, textvariable=self.task, bg=BG, fg=TEXT,
                                   insertbackground=TEXT, relief="flat", font=(FONT, 11),
                                   highlightthickness=1, highlightbackground=EDGE,
                                   highlightcolor=MINT)
        self.task_entry.grid(row=1, column=0, sticky="ew", ipady=5, pady=(8, 5))
        options = tk.Frame(timer, bg=CARD)
        options.grid(row=2, column=0, sticky="ew")
        self.minutes = tk.StringVar(value=f"{self.model.timer.duration / 60:g}")
        self.minute_entry = tk.Entry(options, textvariable=self.minutes, width=7, bg=BG, fg=TEXT,
                                     insertbackground=TEXT, relief="flat", font=(FONT, 11))
        self.minute_entry.pack(side="left", ipady=7)
        label(options, " minutes  ", 10, MUTED).pack(side="left")
        self.mode = tk.StringVar(value="Countdown" if self.model.timer.mode == "down" else "Count up")
        self.mode_select = ttk.Combobox(options, textvariable=self.mode, values=("Countdown", "Count up"),
                                        state="readonly", width=12)
        self.mode_select.pack(side="left")
        self.clock_label = label(timer, size=36, bold=True)
        self.clock_label.grid(row=3, column=0, sticky="w", pady=(2, 0))
        self.progress = ttk.Progressbar(timer, style="Buddy.Horizontal.TProgressbar", maximum=1)
        self.progress.grid(row=4, column=0, sticky="ew", pady=(3, 5))
        self.timer_caption = label(timer, size=10, color=MUTED, justify="left", anchor="w")
        self.timer_caption.grid(row=5, column=0, sticky="ew")
        actions = tk.Frame(timer, bg=CARD)
        actions.grid(row=6, column=0, sticky="w", pady=(11, 0))
        self.start_button = button(actions, "Start timer", self.start_timer, True)
        self.pause_button = button(actions, "Pause", self.pause_timer)
        reset_button = button(actions, "Reset", self.reset_timer)
        self.quick_button = button(actions, "10 sec test", self.quick_timer)
        timer_buttons = (self.start_button, self.pause_button, reset_button, self.quick_button)
        for index, action in enumerate(timer_buttons):
            action.grid(row=0, column=index, sticky="w", padx=(0, 5), pady=(0, 4))

        attention = self.card(right, row=1, column=0, sticky="nsew")
        attention.columnconfigure(0, weight=1)
        self.alert_count = label(attention, size=11, color=PINK, bold=True)
        self.alert_count.grid(row=0, column=0, sticky="w")
        self.alert_title = label(attention, "All clear", 17, bold=True, anchor="w", justify="left", wraplength=480)
        self.alert_title.grid(row=1, column=0, sticky="ew", pady=(10, 3))
        self.alert_detail = label(attention, size=10, color=MUTED, justify="left", anchor="w", wraplength=480)
        self.alert_detail.grid(row=2, column=0, sticky="ew")
        self.queue_label = label(attention, size=10, color=MUTED, justify="left", anchor="w", wraplength=480)
        self.queue_label.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        alert_actions = tk.Frame(attention, bg=CARD)
        alert_actions.grid(row=4, column=0, sticky="w", pady=(10, 0))
        self.ack_button = button(alert_actions, "Got it", self.acknowledge, True)
        self.ack_button.pack(side="left")
        button(alert_actions, "Alert queue  F6", self.open_alert_queue, padx=8).pack(side="left", padx=(8, 0))

        tests = self.card(shell, row=2, column=0, sticky="ew", pady=(14, 0))
        label(tests, "TRY THE SIGNALS", 10, BLUE, True).pack(anchor="w")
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
        for index, action in enumerate(test_buttons):
            action.grid(row=index // 3, column=index % 3, sticky="w")
        self.motion = tk.BooleanVar(value=not self.model.reduced_motion)
        tk.Checkbutton(tests, text="Gentle animation", variable=self.motion, command=self.change_motion,
                       bg=CARD, fg=TEXT, selectcolor=BG, activebackground=CARD,
                       activeforeground=TEXT, font=(FONT, 10), takefocus=True).pack(anchor="w", pady=(5, 0))
        self.footer = label(shell, self.message, 9, MUTED, anchor="w", justify="left", wraplength=990)
        self.footer.grid(row=3, column=0, sticky="ew", pady=(10, 0))

        layout = None

        def reflow(event):
            nonlocal layout
            wide = event.width >= px(835)
            if wide != layout:
                layout = wide
                body.columnconfigure(0, weight=0 if wide else 1, minsize=px(310) if wide else 0)
                left.grid_configure(row=0 if wide else 1, column=0,
                                    padx=(0, px(14)) if wide else 0, pady=0 if wide else (px(14), 0))
                right.grid_configure(row=0, column=1 if wide else 0)
                (left if wide else right).lower(right if wide else left)
                columns = 7 if wide else 3
                for index, action in enumerate(test_buttons):
                    action.grid_configure(row=index // columns, column=index % columns)
            content_width = max(event.width, page.min_content_width) - px(32)
            self.footer.configure(wraplength=content_width)
            detail_width = content_width - px(42 + (324 if wide else 0))
            for widget in (self.timer_caption, self.alert_title, self.alert_detail, self.queue_label):
                widget.configure(wraplength=detail_width)
            timer_columns = 2 if detail_width < px(400) else 4
            for index, action in enumerate(timer_buttons):
                action.grid_configure(row=index // timer_columns, column=index % timer_columns)

        page.canvas.bind("<Configure>", reflow, add="+")
        menu = tk.Menu(self.root)
        view = tk.Menu(menu, tearoff=False)
        menu.add_cascade(label="View", menu=view, underline=0)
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
        view.add_command(label="Codex activity…", command=self.open_codex_activity)
        view.add_command(label="Name alerts…", command=self.open_name_alerts)
        if self.calendar_sync is not None:
            view.add_command(label="Google Calendar…", command=self.open_google_calendar)
        view.add_command(label="Prism sleep…", command=self.open_prism_sleep)
        view.add_command(label="Prism firmware…", command=self.open_prism_update)
        view.add_separator()
        for name, section in (("Timer", timer), ("Alerts", attention), ("Buddy and prism", left), ("Test signals", tests)):
            view.add_command(label=name, command=lambda target=section: page.jump_to(target))
        self.root.configure(menu=menu)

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
        self.buddy.symbol_view = mode == 'symbol'
        if self.compact is not None:
            self.compact_buddy.symbol_view = mode == 'symbol'
        if self.prism:
            self.prism.set_display_mode(mode)
        self.render()

    def open_prism_setup(self):
        if self.prism_setup is not None and self.prism_setup.winfo_exists():
            self.prism_setup.lift()
            return
        try:
            from firmware.prism_test.setup_prism import open_prism_setup
            self.prism_setup = open_prism_setup(self.root, self.state_path.parent)
        except ImportError as exc:
            messagebox.showerror("Prism setup unavailable",
                                 f"Prism setup requires the USB serial package. {exc}", parent=self.root)

    def open_prism_update(self):
        window = self.prism_update_window
        if window is not None and window.winfo_exists():
            window.lift()
        else:
            self.prism_update_window = open_prism_update(self.root, self.state_path.parent)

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

    def open_prism_sleep(self):
        window = tk.Toplevel(self.root)
        window.title("Prism sleep")
        page = ScrollPane(window)
        content = ttk.Frame(page.canvas, padding=16)
        page.set_content(content)
        enabled = tk.BooleanVar(value=self.model.prism_idle_sleep)
        minutes = tk.StringVar(value=str(self.model.prism_idle_minutes))
        ttk.Checkbutton(content, text="Sleep when idle", variable=enabled).grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(content, text="Minutes before sleep").grid(row=1, column=0, sticky="w", pady=8)
        ttk.Entry(content, textvariable=minutes, width=8).grid(row=1, column=1, sticky="w", padx=(12, 0))
        detail = tk.StringVar(value="Idle sleep starts when the prism is idle and the alert queue is empty.")
        ttk.Label(content, textvariable=detail, wraplength=px(320)).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

        def save():
            timeout = minutes.get().strip()
            if (not timeout.isascii() or not timeout.isdigit() or len(timeout) > 4 or
                    not 1 <= int(timeout) <= MAX_IDLE_SLEEP_MINUTES):
                detail.set(f"Enter a whole number from 1 to {MAX_IDLE_SLEEP_MINUTES} minutes.")
                return
            previous = self.model.prism_idle_sleep, self.model.prism_idle_minutes
            self.model.prism_idle_sleep, self.model.prism_idle_minutes = enabled.get(), int(timeout)
            if not self.persist():
                self.model.prism_idle_sleep, self.model.prism_idle_minutes = previous
                detail.set("The sleep setting could not be saved.")
                return
            if self.prism:
                self.prism.set_idle_sleep(int(timeout) if enabled.get() else 0)
            window.destroy()

        ttk.Button(content, text="Save", command=save).grid(row=3, column=0, sticky="w", pady=(12, 0))
        ttk.Button(content, text="Cancel", command=window.destroy).grid(row=3, column=1, sticky="e", pady=(12, 0))
        window.bind("<Escape>", lambda event: window.destroy())
        content.update_idletasks()
        fit_window(window, max(px(365), content.winfo_reqwidth() + px(20)), content.winfo_reqheight() + px(12))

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
                if not enabled.get() and self.prism:
                    self.prism.set_schedule(None, None, force_clear=True)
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
                if not schedule and self.prism:
                    self.prism.set_schedule(None, None, force_clear=True)
                message = 'Saved.' if self.prism else 'Saved. Pair the prism to apply this schedule.'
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
        if not self.prism or not self.schedule:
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
            self.prism.set_schedule(level, slot)
            self.schedule_target_text = f'Schedule target: {level}% (USB override may be active)'
            self.schedule_error = ''
        except (ValueError, OverflowError) as exc:
            if self.schedule_config and self.schedule_config.get('mode') == 'solar':
                self.schedule_target_text = ''
                reason = 'Astral is not installed' if str(exc).startswith('Sunrise/sunset scheduling needs Astral') else 'sunrise/sunset unavailable for this date'
                self.schedule_error = f'Solar schedule paused ({reason}); holding last brightness. Retrying in one minute.'
                return
            self.prism.set_schedule(None, None, force_clear=True)
            self.schedule = None
            self.schedule_target_text = ''
            self.schedule_error = f'Brightness schedule paused: {exc}'

    def apply_pet(self, key):
        pet = self.library.select(key)
        self.selected_pet, self.pet = key, pet
        self.buddy.pet = pet
        self.buddy.last_mood = None
        if self.compact is not None:
            self.compact_buddy.pet = pet
            self.compact_buddy.last_mood = None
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
        if self.started:
            return
        self.task.set("Ten-second timer test")
        self.minutes.set(str(10 / 60))
        self.mode.set("Countdown")
        self.start_timer()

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

    def microphone_status(self):
        status = self.name_listener.status if self.name_listener else "Off"
        return f"Microphone: {status}"

    def open_name_alerts(self):
        if self.name_window and self.name_window.winfo_exists():
            self.name_window.lift()
            return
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

    def clear_simulations(self):
        self.usage_preview = None
        self.connection_preview = None
        self.load_preview = None
        self.test_usage_transition = UsageTransition()
        self.model.clear_simulations()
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
        if self.prism:
            self.prism.set_alert_pulses(self.model.prism_pulses)
        self.changed()

    def acknowledge(self, event=None):
        if self.foreground_key is not None:
            self.model.acknowledge(self.foreground_key)
            self.changed()

    def open_reply_badge(self, event):
        badge = event.widget.bbox("finished_replies")
        if badge and badge[0] <= event.x < badge[2] and badge[1] <= event.y < badge[3]:
            self.open_alert_queue(event, focus_replies=True)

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
        badge_keys = {alert.key for alert in attention.parked_replies}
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

    def render(self):
        codex = self.usage_monitor.snapshot if self.usage_monitor else UsageProbe()
        internet, services = self.network_monitor.internet, {"Codex": codex.reachable}
        if self.connection_preview:
            internet = self.connection_preview != "network"
            services["Codex"] = False
        self.model.connection_issue = issue = connection_issue(internet, services)
        live = codex.reading
        now = self.model.timer_clock()
        working = bool(self.model.counts()[0] or self.model.timer.running)
        recovering = self.live_usage_transition.observe(live, working, now)
        usage_transition = self.live_usage_transition if self.usage_preview is None else self.test_usage_transition
        self.model.codex_usage = live if self.usage_preview is None else self.usage_preview
        self.model.usage_recovering = recovering if self.usage_preview is None else usage_transition.observe(
            self.usage_preview, working, now)
        self.model.usage_closed_working = bool(usage_transition.closed_working)
        t = self.model.timer
        attention = self.model.attention()
        value = self.model.timer_reading()
        shown = value if self.started else self.preview_value()
        self.clock_label.config(text=clock_text(shown))
        fraction = value / t.duration if t.mode == "down" else min(1, value / t.duration)
        self.progress["value"] = fraction if self.started else (1 if self.mode.get() == "Countdown" else 0)
        if t.finished:
            caption = "Finished · reset to start another timer"
        elif self.started:
            caption = ("Running" if t.running else "Paused") + (" · time remaining" if t.mode == "down" else " · elapsed time; no automatic stop")
        else:
            caption = "Time remaining" if self.mode.get() == "Countdown" else "Elapsed time · duration sets the bar's reference"
        self.timer_caption.config(text=caption)
        self.start_button.config(text="Running" if t.running else ("Resume" if self.started and not t.finished else "Start timer"),
                                 state="disabled" if t.running or t.finished else "normal")
        self.pause_button.config(state="normal" if t.running else "disabled")
        self.quick_button.config(state="disabled" if self.started else "normal")
        for widget in (self.task_entry, self.minute_entry):
            widget.config(state="disabled" if self.started else "normal", disabledbackground=CARD, disabledforeground=MUTED)
        self.mode_select.config(state="disabled" if self.started else "readonly")
        mood = self.model.mood(attention)
        load_flags = self.load_monitor.flags if self.load_preview is None else self.load_preview
        low_usage = self.model.codex_usage is not None and self.model.codex_usage.level == "near"
        if self.prism:
            self.prism.set_usage_animation(not self.model.reduced_motion)
            self.prism.set_snapshot(display_snapshot(self.model, self.started, attention, timer_value=value),
                                    countdown=countdown_snapshot(self.model), load_flags=load_flags)
            extra = self.schedule_error or self.schedule_target_text
            lines = [f"Prism: {self.prism.status}"]
            timer_status = self.prism.countdown_status()
            if timer_status:
                lines.append(timer_status)
            if extra:
                lines.append(extra)
            if self.model.prism_idle_sleep and self.prism.idle_sleep_supported is False:
                lines.append("Auto-sleep requires newer prism firmware.")
            if self.prism.name_label_supported is False:
                lines.append("The Name Alert label requires newer prism firmware.")
            if self.prism.input_label_supported is False:
                lines.append("The Input needed label requires newer prism firmware.")
            if self.prism.calendar_label_supported is False:
                lines.append("Calendar labels require newer prism firmware.")
            if self.model.codex_usage and self.model.codex_usage.label and self.prism.usage_label_supported is False:
                lines.append("Codex usage labels require newer prism firmware.")
            if low_usage and self.prism.low_usage_supported is False:
                lines.append("Red usage artwork requires newer prism firmware.")
            if not self.model.reduced_motion and self.prism.status_loop_supported is False:
                lines.append("Prism status loops require newer firmware.")
            if issue and self.prism.connection_supported is False:
                lines.append("Connection artwork requires newer prism firmware.")
            if load_flags and self.prism.load_supported is False:
                lines.append("CPU and GPU indicators require newer prism firmware.")
            self.prism_status.config(text="\n".join(lines))
        else:
            self.prism_status.config(text="Prism: not paired" + (f"\n{self.schedule_error}" if self.schedule_error else ''))
        queue = attention.pending
        current = attention.foreground
        self.foreground_key = current.key if current else None
        parked = attention.parked_replies
        total = len(queue)
        pending = f"{total} pending alert" if total == 1 else f"{total} pending alerts"
        repeats = f"  (×{current.count})" if current and current.count > 1 else ""
        status = self.model.status(attention)
        usage = self.model.codex_usage.label if self.model.codex_usage else ""
        connection_label = issue.label if issue else ""
        cpu = "CPU busy" if load_flags & CPU_BUSY else "One logical CPU busy" if load_flags & CORE_BUSY else ""
        hardware = " · ".join(part for part in (cpu, "GPU busy" if load_flags & GPU_BUSY else "") if part)
        notes = tuple(value for value in (connection_label, usage, hardware) if value and value != status)
        buddy_caption = "\n".join((status, *notes))
        self.activity_label.config(text=self.activity_status())
        self.microphone_label.config(text=self.microphone_status())
        signature = (mood, buddy_caption, self.foreground_key, len(parked), tuple(self.model.counts()),
                     tuple((a.key, a.count) for a in queue),
                     tuple((k, v.turn, v.status) for k, v in self.model.sessions.items()))
        if signature != self.last_render:
            self.buddy_status.config(text=buddy_caption, fg=AMBER if usage or issue else TEXT)
            self.alert_count.config(text=pending)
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
                elif current.kind == "reply":
                    hint = "This reply moves to the green badge after 15 seconds."
                    ack_label = "Got it  F5"
                else:
                    hint = "Stays here until you acknowledge it."
                    ack_label = "Dismiss notice  F5" if current.kind == "input" else "Got it  F5"
                self.queue_label.config(text=breakdown or hint)
                self.ack_button.config(text=ack_label, state="normal" if current.dismissible else "disabled")
            else:
                self.alert_title.config(text=status if parked or waiting else "All clear", fg=TEXT)
                detail = "Alerts stay here until acknowledged."
                if waiting:
                    detail = "Open Alert queue to resolve waiting test requests."
                elif parked:
                    detail = "Open Alert queue or click the green badge to review finished replies."
                self.alert_detail.config(text=detail)
                self.queue_label.config(text=breakdown)
                self.ack_button.config(state="disabled", text="Got it")
            self.last_render = signature
        artwork = {"low_usage": low_usage, "closed_working": self.model.usage_closed_working,
                   "connection": issue if mood == "connection" else None}
        self.buddy.draw(mood, not self.model.reduced_motion, **artwork)
        self.buddy.draw_reply_badge(len(parked))
        self.buddy.draw_load_badges(load_flags)
        self.sync_alert_queue(attention)
        if self.compact is not None:
            self.compact_buddy.draw(mood, not self.model.reduced_motion, **artwork)
            self.compact_buddy.draw_reply_badge(len(parked))
            self.compact_buddy.draw_load_badges(load_flags)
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
        button(panel, "Alert queue  F6", lambda: self.open_alert_queue(parent=compact)).pack(fill="x", pady=(6, 0))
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
        prism_finished = self.prism and self.model.finish_countdown(self.prism.take_finished_countdown())
        if prism_finished or self.model.tick():
            self.persist()
        if self.activity_receiver:
            for event in self.activity_receiver.drain():
                self.activity_seen = True
                self.model.codex_event(*event)
        if self.desktop_activity:
            self.desktop_activity.working_turns = self.model.codex_working_turns()
        if self.name_listener and self.name_listener.take_hit():
            self.model.heard_name()
        if self.calendar_sync is not None:
            for event in self.calendar_sync.tick():
                self.model.notify(f"calendar:{event.key}", "calendar", "Calendar event", event.title)
        self.update_brightness_schedule()
        self.render()
        moving = self.buddy.usage_in_motion or (self.compact is not None and self.compact_buddy.usage_in_motion)
        self.root.after(35 if moving else 200, self.refresh)

    def close(self):
        self.model.tick()
        self.persist()
        self.running = False
        self.network_monitor.close()
        self.load_monitor.close()
        if self.tray:
            self.tray.close()
        self.stop_activity_receiver()
        if self.name_listener:
            self.name_listener.stop()
            self.name_listener.worker.join(timeout=0.3)
        if self.prism:
            self.prism.close()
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
    root = tk.Tk()
    if args.smoke_test:
        with tempfile.TemporaryDirectory(prefix="deskbuddy-smoke-") as temp:
            app = App(root, Path(temp) / "state.json", args.pet_sheet, args.pet_config)
            app.name_alert()
            app.open_compact()
            root.after(300, app.close)
            root.mainloop()
        print("Both desktop windows rendered successfully.")
    else:
        if args.start_in_tray:
            root.withdraw()
        try:
            app = App(root, args.state, args.pet_sheet, args.pet_config)
        except (ValueError, OSError) as exc:
            root.destroy()
            parser.error(str(exc))
        if args.start_in_tray:
            app.hide_to_tray(login_deadline=time.monotonic() + 10)
        root.mainloop()


if __name__ == "__main__":
    main()
