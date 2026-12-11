"""Settings and a live 240-pixel preview for the prism idle display."""

from dataclasses import replace
import time
import tkinter as tk
from tkinter import ttk

from .carousel import CarouselOptions, CarouselRotation
from .idle_clock import ClockOptions, DATES, FONTS, HANDS, LEGENDS
from .idle_graphs import DEFAULT_DISPLAYS, GRAPH_MODES, IDLE_DISPLAYS
from .model import MAX_IDLE_SLEEP_MINUTES
from .window_layout import ScrollPane, fit_window


def open_idle_clock_window(parent, model, save, make_preview, draw_sample):
    window = tk.Toplevel(parent)
    window.title("Prism idle display")
    page = ScrollPane(window)
    content = ttk.Frame(page.canvas, padding=16)
    page.set_content(content)
    idle_mode = ("keep" if model.keep_default_display else
                 model.idle_graph or ("blank" if model.prism_idle_sleep else "clock"))
    idle_choice = tk.StringVar(window, IDLE_DISPLAYS[idle_mode])
    delay = tk.StringVar(master=window, value=str(model.prism_idle_minutes))
    seconds = tk.BooleanVar(master=window, value=model.idle_clock.seconds)
    offline = tk.BooleanVar(master=window)
    defaults = {**DEFAULT_DISPLAYS, "carousel": "Carousel"}
    default_mode = "carousel" if model.carousel.enabled else model.default_graph or model.idle_clock.placement
    default_choice = tk.StringVar(window, defaults[default_mode])
    preview_idle = tk.BooleanVar(window, default_mode == "idle")
    clear = tk.BooleanVar(window, model.idle_clock.transparent)
    activity = tk.StringVar(window, "Working")
    modes = ttk.LabelFrame(content, text="Default display", padding=5)
    modes.grid(row=0, column=0, sticky="ew")
    default_picker = ttk.Combobox(modes, textvariable=default_choice, values=tuple(defaults.values()),
                                  state="readonly", width=31)
    default_picker.pack(fill="x")
    default_choice.trace_add("write", lambda *_: preview_idle.set(False))
    transparent = ttk.Checkbutton(modes, text="Transparent clock background", variable=clear)
    transparent.pack(anchor="w")
    idle = ttk.LabelFrame(content, text="After idle delay", padding=5)
    idle.grid(row=1, column=0, sticky="ew", pady=(6, 0))
    ttk.Combobox(idle, textvariable=idle_choice, values=tuple(IDLE_DISPLAYS.values()),
                 state="readonly", width=19).pack(fill="x")
    idle_choice.trace_add("write", lambda *_: preview_idle.set(True))
    ttk.Label(content, text="Idle delay in minutes").grid(row=2, column=0, sticky="w", pady=(8, 0))
    delay_entry = ttk.Entry(content, textvariable=delay, width=7)
    delay_entry.grid(row=3, column=0, sticky="w")

    pickers = {}
    choices = {"face": {"digital": "Digital", "analog": "Analog"}, "font": FONTS,
               "hands": HANDS, "legend": LEGENDS, "date": DATES}
    for i, (field, title) in enumerate((("face", "Clock type"), ("font", "Digital font"), ("hands", "Analog hands"),
                                       ("legend", "Dial markings"), ("date", "Date window"))):
        row = 4 + i*2
        ttk.Label(content, text=title).grid(row=row, column=0, sticky="w", pady=(6, 0))
        picker = ttk.Combobox(content, values=tuple(choices[field].values()), state="readonly", width=19)
        picker.set(choices[field][getattr(model.idle_clock, field)])
        picker.grid(row=row+1, column=0, sticky="ew")
        pickers[field] = picker

    seconds_toggle = ttk.Checkbutton(content, text="Show seconds", variable=seconds)
    seconds_toggle.grid(row=14, column=0, sticky="w", pady=(8, 0))
    preview_panel = ttk.Frame(content, padding=(18, 0, 0, 0))
    preview_panel.grid(row=0, column=1, rowspan=15, sticky="n")
    ttk.Label(preview_panel, text="Prism preview").pack(anchor="w", pady=(0, 5))
    canvas = make_preview(preview_panel)
    canvas.pack()
    ttk.Checkbutton(preview_panel, text="Preview after idle delay", variable=preview_idle).pack(anchor="w", pady=(5, 0))
    offline_toggle = ttk.Checkbutton(preview_panel, text="Preview Offline indicator", variable=offline)
    offline_toggle.pack(anchor="w", pady=(5, 0))
    examples = ttk.LabelFrame(preview_panel, text="Preview activity", padding=5)
    examples.pack(fill="x", pady=5)
    for name in ("Idle", "Working", "Input needed"):
        ttk.Radiobutton(examples, text=name, variable=activity, value=name).pack(anchor="w")
    carousel_panel = ttk.LabelFrame(preview_panel, text="Carousel order", padding=5)
    rotation = CarouselRotation()

    def next_preview():
        preview_idle.set(False)
        rotation.advance()

    chosen = {}
    for index, (view, title) in enumerate(DEFAULT_DISPLAYS.items()):
        short = "Clock overlay" if view == "overlay" else title
        chosen[view] = tk.BooleanVar(window, view in model.carousel.views)
        ttk.Checkbutton(carousel_panel, text=short, variable=chosen[view]).grid(
            row=index // 2, column=index % 2, sticky="w", padx=(0, 6))
    dwell = tk.StringVar(window, str(model.carousel.seconds))
    ttk.Label(carousel_panel, text="Seconds per view").grid(row=4, column=0, sticky="w", pady=(5, 0))
    ttk.Entry(carousel_panel, textvariable=dwell, width=6).grid(row=4, column=1, sticky="w", pady=(5, 0))
    ttk.Button(carousel_panel, text="Next preview", command=next_preview).grid(
        row=5, column=0, columnspan=2, sticky="w", pady=(5, 0))
    detail = tk.StringVar(master=window)
    ttk.Label(content, textvariable=detail, wraplength=420).grid(row=15, column=0, columnspan=2, sticky="w", pady=(6, 0))
    buttons = ttk.Frame(content)
    buttons.grid(row=16, column=0, columnspan=2, sticky="e", pady=(8, 0))

    def options():
        selected = {field: next(key for key, value in choices[field].items() if value == picker.get())
                    for field, picker in pickers.items()}
        mode = selected_default()
        placement = model.idle_clock.placement if mode == "carousel" else mode
        if placement in GRAPH_MODES:
            placement = "idle"
        return ClockOptions(**selected, seconds=seconds.get(), placement=placement, transparent=clear.get())

    def selected_default():
        return next(key for key, title in defaults.items() if title == default_choice.get())

    def carousel_options():
        if selected_default() != "carousel":
            return replace(model.carousel, enabled=False)
        value = dwell.get().strip()
        seconds = int(value) if value.isascii() and value.isdigit() and len(value) <= 3 else 0
        return CarouselOptions(True, tuple(view for view, checked in chosen.items() if checked.get()), seconds)

    def selected_idle():
        return next(key for key, title in IDLE_DISPLAYS.items() if title == idle_choice.get())

    def apply():
        selected = selected_idle()
        value = str(model.prism_idle_minutes) if selected == "keep" else delay.get().strip()
        if not value.isascii() or not value.isdigit() or len(value) > 4 or not 1 <= int(value) <= MAX_IDLE_SLEEP_MINUTES:
            detail.set("Enter a whole number from 1 to 1440 minutes.")
            return
        default = selected_default()
        try:
            carousel = carousel_options()
        except ValueError as exc:
            detail.set(str(exc))
            return
        error = save(selected == "blank", int(value), options(), selected if selected in GRAPH_MODES else "",
                     model.default_graph if carousel.enabled else default if default in GRAPH_MODES else "",
                     carousel, selected == "keep")
        if error:
            detail.set(error)
        else:
            window.destroy()

    ttk.Button(buttons, text="Save", command=apply).pack(side="left")
    ttk.Button(buttons, text="Cancel", command=window.destroy).pack(side="left", padx=(6, 0))
    window.bind("<Escape>", lambda event: window.destroy())
    preview_timer = None

    def refresh():
        nonlocal preview_timer
        current = options()
        selected = selected_idle()
        graph = selected if selected in GRAPH_MODES else ""
        default = selected_default()
        after_delay = preview_idle.get() and selected != "keep"
        delay_entry.state(("disabled" if selected == "keep" else "!disabled",))
        if default == "carousel" and not carousel_panel.winfo_manager():
            carousel_panel.pack(fill="x", pady=(4, 0))
        elif default != "carousel":
            carousel_panel.pack_forget()
        if default == "carousel":
            try:
                carousel = carousel_options()
            except ValueError:
                views = tuple(view for view, checked in chosen.items() if checked.get())
                carousel = CarouselOptions(True, views) if len(views) >= 2 else CarouselOptions(True)
            default = rotation.view(carousel, time.monotonic(),
                                    paused=after_delay or offline.get() or activity.get() == "Input needed")
            clock_selected = any(view in ("main", "overlay") for view in carousel.views)
            overlay_selected = "overlay" in carousel.views
        else:
            clock_selected = default in ("main", "overlay")
            overlay_selected = default == "overlay"
        default_graph = default if default in GRAPH_MODES else ""
        current = replace(current, placement="idle" if default_graph else default)
        off = selected != "clock" and not clock_selected
        transparent.state(("!disabled" if overlay_selected and current.face == "digital" else "disabled",))
        for radio in examples.winfo_children():
            radio.state(("disabled" if after_delay else "!disabled",))
        for field, picker in pickers.items():
            analog_only = field in ("hands", "legend", "date")
            active = field == "face" or analog_only == (current.face == "analog")
            picker.configure(state="readonly" if not off and active else "disabled")
        seconds_toggle.state(("disabled" if off else "!disabled",))
        offline_available = selected != "blank" if after_delay else default not in ("idle", "overlay")
        offline_toggle.state(("!disabled" if offline_available else "disabled",))
        try:
            draw_sample(canvas, current, activity.get(), selected == "blank", offline.get() and offline_available,
                        graph, default_graph, after_delay=after_delay)
        except (ImportError, OSError, ValueError):
            canvas.delete("all")
            detail.set("Prism preview could not load. Check the image tools and selected pet.")
        preview_timer = window.after(140, refresh)

    def cancel_preview(event):
        if event.widget == window and preview_timer is not None:
            window.after_cancel(preview_timer)

    window.bind("<Destroy>", cancel_preview)
    refresh()
    content.update_idletasks()
    fit_window(window, content.winfo_reqwidth() + 18, content.winfo_reqheight() + 8)
    return window
