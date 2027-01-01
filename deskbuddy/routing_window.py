"""Shared alert rules and per-prism delivery, with no writes before Save."""

import tkinter as tk
from tkinter import ttk

from .alert_rules import AlertRules, EFFECTS, INTERRUPTS, NOTICES, Routing, SOURCES
from .window_layout import ScrollPane, fit_window


def open_routing_window(parent, shared, save, device=None):
    window = tk.Toplevel(parent)
    title = f"Sources & alerts — {device.name}" if device else "Shared alert rules"
    window.title(title)
    window.transient(parent)
    footer = ttk.Frame(window, padding=(12, 8))
    footer.pack(side="bottom", fill="x")
    page = ScrollPane(window)
    content = ttk.Frame(page.canvas, padding=14)
    page.set_content(content)
    ttk.Label(content, text=title, font=("Segoe UI", 12, "bold"), wraplength=460).pack(anchor="w")
    routing = device.routing if device else Routing()
    inherit = tk.BooleanVar(window, bool(device and routing.rules is None))
    sources = {}
    if device:
        tabs = ttk.Notebook(content)
        tabs.pack(fill="x", pady=8)
        delivery = ttk.Frame(tabs, padding=10)
        rules = ttk.Frame(tabs, padding=10)
        tabs.add(delivery, text="Live sources")
        tabs.add(rules, text="Alerts & carousel")
        ttk.Label(delivery, text="Choose what reaches this prism. Other rooms and the desktop queue "
                  "are unaffected.", wraplength=395).grid(row=0, columnspan=2, sticky="w", pady=(0, 10))
        for i, (source, name) in enumerate(SOURCES.items()):
            sources[source] = tk.BooleanVar(window, source not in routing.muted)
            ttk.Checkbutton(delivery, text=name, variable=sources[source]).grid(
                row=i // 2 + 1, column=i % 2, sticky="w", pady=5, padx=(0, 18))
        ttk.Label(delivery, text="Turning off Timer clears the countdown on this prism when connected. "
                  "CPU / GPU lights are separate from graph layouts.", wraplength=395).grid(
                      row=6, columnspan=2, sticky="w", pady=12)
        ttk.Button(delivery, text="Select all sources", command=lambda: select_all()).grid(row=7, column=0, sticky="w")
        ttk.Button(delivery, text="Clear selection", command=lambda: select_all(False)).grid(row=7, column=1, sticky="w")
        ttk.Checkbutton(rules, text="Follow shared alert rules", variable=inherit).pack(anchor="w", pady=(0, 6))
    else:
        rules = ttk.Frame(content)
        rules.pack(fill="x", pady=8)
        ttk.Label(rules, text="Question timing applies to the desktop. Prisms follow these rules unless "
                  "customized under Sources & alerts.", wraplength=410).pack(anchor="w", pady=(0, 8))

    def select_all(value=True):
        for var in sources.values():
            var.set(value)

    grid = ttk.Frame(rules)
    grid.pack(fill="x")
    for column, heading in enumerate(("Notice", "On this prism" if device else "On prisms", "Interrupt carousel")):
        ttk.Label(grid, text=heading).grid(row=0, column=column, sticky="w", padx=(0, 14), pady=(0, 3))
    choices, checks, interrupts = {}, {}, {}
    for row, (kind, label) in enumerate(INTERRUPTS.items(), 1):
        ttk.Label(grid, text=label).grid(row=row, column=0, sticky="w", padx=(0, 10))
        if kind in NOTICES:
            picker = choices[kind] = ttk.Combobox(grid, values=tuple(EFFECTS.values()), state="readonly", width=15)
            picker.grid(row=row, column=1, sticky="ew", padx=(0, 14), pady=2)
            picker.bind("<<ComboboxSelected>>", lambda _: update())
        else:
            ttk.Label(grid, text="Status").grid(row=row, column=1, sticky="w")
        interrupts[kind] = tk.BooleanVar(window)
        checks[kind] = ttk.Checkbutton(grid, variable=interrupts[kind])
        checks[kind].grid(row=row, column=2)
    presets = ttk.Frame(rules)
    presets.pack(fill="x", pady=7)
    ttk.Label(presets, text="Interruptions").pack(side="left", padx=(0, 8))

    def preset(allowed):
        for kind, var in interrupts.items():
            var.set(kind in allowed)

    buttons = []
    for name, allowed in (("All", INTERRUPTS), ("None", ()), ("Name + calendar", ("name", "calendar"))):
        btn = ttk.Button(presets, text=name, command=lambda kinds=allowed: preset(kinds))
        btn.pack(side="left", padx=2)
        buttons.append(btn)
    timings = ttk.LabelFrame(rules, text="Time in front", padding=8)
    timings.pack(fill="x", pady=(2, 8))
    minutes, seconds = tk.StringVar(window), tk.StringVar(window)
    fields = []
    for row, (name, value, unit, limit) in enumerate((
            ("Question", minutes, "minutes", 1440), ("Out of usage", seconds, "seconds", 600))):
        ttk.Label(timings, text=name).grid(row=row, column=0, sticky="w", padx=(0, 14))
        field = ttk.Spinbox(timings, textvariable=value, from_=1, to=limit, width=6)
        field.grid(row=row, column=1, pady=2)
        fields.append(field)
        ttk.Label(timings, text=unit).grid(row=row, column=2, sticky="w", padx=6)
    ttk.Label(timings, wraplength=384, text="Questions move to the envelope. Out of usage stays on the "
              "pet while clocks and graphs resume.").grid(row=2, columnspan=3, sticky="w", pady=(5, 0))
    ttk.Label(rules, wraplength=418, justify="left", text=(
        "Unchecked notices leave the carousel running. Pulse twice returns to the normal display. "
        "Keep pulsing lasts until the notice clears. Steady shows the notice without pulsing. "
        "Off hides it on this prism.\n\nDefault uses the existing priority pulse setting. "
        "Quiet hours still apply. Update firmware for all pulse patterns.")).pack(anchor="w")

    def update():
        locked = inherit.get()
        for button in buttons + fields:
            button.state(("disabled" if locked else "!disabled",))
        for picker in choices.values():
            picker.configure(state="disabled" if locked else "readonly")
        for kind, check in checks.items():
            off = kind in choices and choices[kind].get() == EFFECTS["off"]
            check.state(("disabled" if locked or off else "!disabled",))

    def load(policy):
        minutes.set(policy.question_minutes)
        seconds.set(policy.usage_seconds)
        for kind, var in interrupts.items():
            var.set(kind not in policy.blocked)
        for kind, picker in choices.items():
            picker.set(EFFECTS[policy.effect(kind)])
        update()

    def current():
        try:
            question_minutes, usage_seconds = int(minutes.get()), int(seconds.get())
        except ValueError:
            raise ValueError("Use whole numbers for both times.") from None
        return AlertRules(tuple(k for k, var in interrupts.items() if not var.get()),
                          tuple((k, tuple(EFFECTS)[p.current()]) for k, p in choices.items() if p.current() > 0),
                          question_minutes, usage_seconds)

    draft = routing.rules or shared

    def toggle(*_):
        nonlocal draft
        if inherit.get():
            try:
                draft = current()
            except ValueError:
                # Following shared rules or resetting can discard invalid edits.
                pass
        load(shared if inherit.get() else draft)

    def reset():
        nonlocal draft
        select_all()
        inherit.set(bool(device))
        draft = shared if device else AlertRules()
        load(draft)

    def apply():
        try:
            if device:
                muted = tuple(k for k, var in sources.items() if not var.get())
                save(Routing(muted, None if inherit.get() else current()))
            else:
                save(current())
        except (ValueError, KeyError, OSError) as exc:
            error.set(f"Could not save. {exc}")
            return
        window.destroy()

    load(draft)
    inherit.trace_add("write", toggle)
    error = tk.StringVar(window)
    ttk.Label(footer, textvariable=error, wraplength=380).pack(anchor="w")
    ttk.Button(footer, text="Mirror everything" if device else "Restore defaults", command=reset).pack(side="left")
    ttk.Button(footer, text="Save", command=apply).pack(side="right")
    ttk.Button(footer, text="Cancel", command=window.destroy).pack(side="right", padx=6)
    window.bind("<Escape>", lambda _: window.destroy())
    window.update_idletasks()
    fit_window(window, content.winfo_reqwidth() + 26, content.winfo_reqheight() + footer.winfo_reqheight() + 20)
    window.grab_set()
    return window
