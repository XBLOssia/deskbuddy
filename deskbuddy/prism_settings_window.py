"""Edit one prism without changing the shared profile or sending preview frames."""

from dataclasses import replace
import time
import tkinter as tk
from tkinter import ttk

from .carousel import CarouselRotation
from .idle_graphs import DEFAULT_DISPLAYS, IDLE_DISPLAYS
from .prism_settings import PrismSettings
from .quiet_hours import QuietHours
from .window_layout import ScrollPane, fit_window


def open_prism_settings(parent, target, model, view, save, make_preview, draw_sample):
    window = tk.Toplevel(parent)
    window.title(f"Display settings — {target.name}")
    window.transient(parent)
    footer = ttk.Frame(window, padding=(14, 8))
    footer.pack(side="bottom", fill="x")
    page = ScrollPane(window)
    body = ttk.Frame(page.canvas, padding=14)
    page.set_content(body)
    controls = ttk.Frame(body)
    controls.grid(row=0, column=0, sticky="nw")
    preview = ttk.Frame(body, padding=(20, 0, 0, 0))
    preview.grid(row=0, column=1, sticky="nw")
    ttk.Label(controls, text=target.name, font=("Segoe UI", 12, "bold"), wraplength=275).pack(anchor="w")
    ttk.Label(controls, text="Shared options follow Prisms → Shared defaults.").pack(anchor="w")
    current = target.settings
    default = model.default_graph or model.idle_clock.placement
    shared = PrismSettings().resolve(model, view, default)
    rotation = CarouselRotation()
    pickers = {}

    def choice(field, title, choices, inherited, selected):
        ttk.Label(controls, text=title).pack(anchor="w", pady=(7, 1))
        options = {None: f"Shared · {inherited}", **choices}
        combo = ttk.Combobox(controls, values=tuple(options.values()), state="readonly", width=36)
        combo.current(tuple(options).index(selected))
        combo.pack(fill="x")
        pickers[field] = combo, tuple(options)
        return combo

    def selected(field):
        combo, keys = pickers[field]
        return keys[combo.current()]

    views = {"character": "Character", "symbol": "Symbol"}
    flags = {True: "On", False: "Off"}
    choice("view", "View", views, views[view], current.view)
    choice("default", "Default display", DEFAULT_DISPLAYS,
           "Carousel" if model.carousel.enabled else DEFAULT_DISPLAYS[default], current.default)
    idle = choice("idle", "After idle delay", IDLE_DISPLAYS, IDLE_DISPLAYS[shared.idle], current.idle)

    def number(title, value, initial):
        row = ttk.Frame(controls)
        row.pack(fill="x", pady=(7, 0))
        enabled = tk.BooleanVar(window, value is not None)
        entry = ttk.Entry(row, width=7)
        entry.insert(0, str(initial if value is None else value))
        entry.pack(side="right")

        def update(*_):
            entry.configure(state="normal" if enabled.get() else "disabled")

        ttk.Checkbutton(row, text=title, variable=enabled).pack(side="left")
        enabled.trace_add("write", update)
        update()

        def read():
            if not enabled.get():
                return None
            try:
                return int(entry.get().strip())
            except ValueError:
                raise ValueError(f"Enter a whole number for {title.lower()}.") from None

        return enabled, read

    delay_on, minutes = number(f"Idle delay (min, shared {shared.minutes})", current.minutes, shared.minutes)
    fixed_on, brightness = number("Fixed brightness (%)", current.brightness, 50)
    choice("motion", "Gentle animation", flags, flags[shared.motion], current.motion)
    choice("pulses", "Priority alert pulses", flags, flags[shared.pulses], current.pulses)
    quiet = current.quiet or shared.quiet
    summary = f"{shared.quiet.start}–{shared.quiet.end}" if shared.quiet.enabled else "Off"
    hours = choice("quiet", "Quiet hours", {False: "Off", True: "Custom times"}, summary,
                   None if current.quiet is None else current.quiet.enabled)
    times = ttk.Frame(controls)
    times.pack(fill="x", pady=(5, 0))
    start, end = tk.StringVar(window, quiet.start), tk.StringVar(window, quiet.end)
    first = ttk.Entry(times, width=7, textvariable=start)
    first.pack(side="left")
    ttk.Label(times, text=" to ").pack(side="left")
    last = ttk.Entry(times, width=7, textvariable=end)
    last.pack(side="left")
    ttk.Label(times, text="  Local time (24h)").pack(side="left")
    names = tk.BooleanVar(window, quiet.allow_name_pulses)
    exception = ttk.Checkbutton(controls, text="Allow name pulses during quiet hours", variable=names)
    exception.pack(anchor="w")

    def update_times(*_):
        for widget in (first, last, exception):
            widget.configure(state="normal" if selected("quiet") else "disabled")

    hours.bind("<<ComboboxSelected>>", update_times)
    update_times()
    ttk.Label(preview, text="Layout preview").pack(anchor="w", pady=(0, 5))
    canvas = make_preview(preview)
    canvas.pack()
    activity = tk.StringVar(window, "Working")
    for name in ("Working", "After idle delay", "Input needed"):
        ttk.Radiobutton(preview, text=name, variable=activity, value=name).pack(anchor="w", pady=(4, 0))
    idle.bind("<<ComboboxSelected>>", lambda _: activity.set("After idle delay"))
    pickers["default"][0].bind("<<ComboboxSelected>>", lambda _: activity.set("Working"))
    ttk.Label(preview, wraplength=232, justify="left", text=(
        "Prisms share the pet and clock design. Choose Symbol for a clock overlay. "
        "Use Sources & alerts to change delivery.\n\n"
        "Fixed brightness replaces the shared schedule here. At 0% even alerts stay dark. "
        "USB adjustments can override the target.")).pack(anchor="w", pady=12)
    error = tk.StringVar(window)
    ttk.Label(footer, textvariable=error, wraplength=480).pack(anchor="w")

    def layout():
        return {field: selected(field) for field in pickers if field != "quiet"}

    def accept():
        try:
            value = selected("quiet")
            custom = None if value is None else QuietHours()
            if value:
                custom = QuietHours(True, start.get().strip(), end.get().strip(), names.get())
            save(PrismSettings(**layout(), minutes=minutes(), brightness=brightness(), quiet=custom))
        except (ValueError, OSError, KeyError) as exc:
            error.set(f"Could not save. {exc}")
            return
        window.destroy()

    def reset():
        for combo, _ in pickers.values():
            combo.current(0)
        delay_on.set(False)
        fixed_on.set(False)
        update_times()
        error.set("")

    ttk.Button(footer, text="Use shared settings", command=reset).pack(side="left")
    ttk.Button(footer, text="Save", command=accept).pack(side="right")
    ttk.Button(footer, text="Cancel", command=window.destroy).pack(side="right", padx=6)
    window.bind("<Escape>", lambda _: window.destroy())

    def refresh():
        nonlocal timer
        sample = activity.get()
        frame = rotation.view(model.carousel, time.monotonic()) if model.carousel.enabled else default
        room = PrismSettings(**layout()).resolve(model, view, frame)
        options = replace(model.idle_clock, placement=room.placement)
        after = sample == "After idle delay"
        try:
            draw_sample(canvas, options, "Idle" if after else sample, room.idle == "blank", False,
                        *room.graphs, after_delay=after and room.idle != "keep",
                        view_mode=room.view, motion=room.motion)
        except (ImportError, OSError, ValueError):
            canvas.delete("all")
            canvas.create_text(120, 120, text="Preview unavailable", fill="white")
        timer = window.after(160, refresh)

    timer = None
    window.bind("<Destroy>", lambda event: window.after_cancel(timer) if event.widget == window and timer else None)
    refresh()
    window.update_idletasks()
    fit_window(window, body.winfo_reqwidth() + 22, body.winfo_reqheight() + footer.winfo_reqheight() + 24)
    window.grab_set()
    pickers["view"][0].focus_set()
    return window
