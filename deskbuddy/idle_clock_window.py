"""Settings and a live 240-pixel preview for the prism idle display."""

from datetime import datetime
import tkinter as tk
from tkinter import ttk

from .idle_clock import BG, ClockArtwork, ClockOptions, DATES, FONTS, HANDS, LEGENDS, SIZE, image_tools
from .model import MAX_IDLE_SLEEP_MINUTES
from .window_layout import ScrollPane, fit_window


def open_idle_clock_window(parent, model, pet, save):
    window = tk.Toplevel(parent)
    window.title("Prism idle display")
    page = ScrollPane(window)
    content = ttk.Frame(page.canvas, padding=16)
    page.set_content(content)
    sleep = tk.BooleanVar(master=window, value=model.prism_idle_sleep)
    delay = tk.StringVar(master=window, value=str(model.prism_idle_minutes))
    seconds = tk.BooleanVar(master=window, value=model.idle_clock.seconds)
    offline = tk.BooleanVar(master=window)
    placement = tk.StringVar(window, model.idle_clock.placement)
    clear = tk.BooleanVar(window, model.idle_clock.transparent)
    activity = tk.StringVar(window, "Working")
    modes = ttk.LabelFrame(content, text="Clock placement", padding=5)
    modes.grid(row=0, column=0, sticky="ew")
    for value, title in (("idle", "After idle delay"), ("main", "Clock as main view"),
                         ("overlay", "Clock over status icon (Symbol view)")):
        ttk.Radiobutton(modes, text=title, variable=placement, value=value).pack(anchor="w")
    transparent = ttk.Checkbutton(modes, text="Transparent clock background", variable=clear)
    transparent.pack(anchor="w")
    idle = ttk.LabelFrame(content, text="After idle delay", padding=5)
    idle.grid(row=1, column=0, sticky="ew", pady=(6, 0))
    ttk.Radiobutton(idle, text="Show clock", variable=sleep, value=False).pack(side="left")
    ttk.Radiobutton(idle, text="Screen off", variable=sleep, value=True).pack(side="left")
    ttk.Label(content, text="Idle delay in minutes").grid(row=2, column=0, sticky="w", pady=(8, 0))
    ttk.Entry(content, textvariable=delay, width=7).grid(row=3, column=0, sticky="w")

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
    canvas = tk.Canvas(preview_panel, width=SIZE, height=SIZE, background="#%02x%02x%02x" % BG,
                       borderwidth=0, highlightthickness=0, takefocus=False)
    canvas.pack()
    picture = canvas.create_image(0, 0, anchor="nw")
    offline_toggle = ttk.Checkbutton(preview_panel, text="Preview Offline indicator", variable=offline)
    offline_toggle.pack(anchor="w", pady=(5, 0))
    examples = ttk.LabelFrame(preview_panel, text="Preview activity", padding=5)
    examples.pack(fill="x", pady=5)
    for name in ("Idle", "Working", "Input needed"):
        ttk.Radiobutton(examples, text=name, variable=activity, value=name).pack(anchor="w")
    detail = tk.StringVar(master=window)
    ttk.Label(content, textvariable=detail, wraplength=420).grid(row=15, column=0, columnspan=2, sticky="w", pady=(6, 0))
    buttons = ttk.Frame(content)
    buttons.grid(row=16, column=0, columnspan=2, sticky="e", pady=(8, 0))

    def options():
        selected = {field: next(key for key, value in choices[field].items() if value == picker.get())
                    for field, picker in pickers.items()}
        return ClockOptions(**selected, seconds=seconds.get(), placement=placement.get(), transparent=clear.get())

    def apply():
        value = delay.get().strip()
        if not value.isascii() or not value.isdigit() or len(value) > 4 or not 1 <= int(value) <= MAX_IDLE_SLEEP_MINUTES:
            detail.set("Enter a whole number from 1 to 1440 minutes.")
            return
        error = save(sleep.get(), int(value), options())
        if error:
            detail.set(error)
        else:
            window.destroy()

    ttk.Button(buttons, text="Save", command=apply).pack(side="left")
    ttk.Button(buttons, text="Cancel", command=window.destroy).pack(side="left", padx=(6, 0))
    window.bind("<Escape>", lambda event: window.destroy())
    artwork = None
    signature = None
    preview_timer = None

    def refresh():
        nonlocal artwork, signature, preview_timer
        current = options()
        off = sleep.get() and current.placement == "idle"
        transparent.state(("!disabled" if current.placement == "overlay" else "disabled",))
        for radio in examples.winfo_children():
            radio.state(("disabled" if current.placement == "idle" else "!disabled",))
        for field, picker in pickers.items():
            analog_only = field in ("hands", "legend", "date")
            active = field == "face" or analog_only == (current.face == "analog")
            picker.configure(state="readonly" if not off and active else "disabled")
        seconds_toggle.state(("disabled" if off else "!disabled",))
        offline_toggle.state(("disabled" if off or current.placement == "overlay" else "!disabled",))
        if not off:
            selected = pet()
            key = current, selected
            try:
                if signature != key:
                    image_tools()
                    from PIL import ImageTk
                    artwork = ClockArtwork(current, selected), ImageTk
                    signature = key
                clock, image_tk = artwork
                kwargs = dict(offline=offline.get(), motion=not model.reduced_motion)
                now = datetime.now()
                picture_data = (clock.preview(now, **kwargs) if current.placement == "idle" else
                                clock.sample(now, activity.get(), **kwargs))
                canvas.photo = image_tk.PhotoImage(picture_data, master=window)
                canvas.itemconfigure(picture, image=canvas.photo)
            except (ImportError, OSError, ValueError):
                canvas.itemconfigure(picture, image="")
                detail.set("Clock preview could not load. Check the clock image tools and selected pet.")
        else:
            canvas.itemconfigure(picture, image="")
        preview_timer = window.after(140, refresh)

    def cancel_preview(event):
        if event.widget == window and preview_timer is not None:
            window.after_cancel(preview_timer)

    window.bind("<Destroy>", cancel_preview)
    refresh()
    content.update_idletasks()
    fit_window(window, content.winfo_reqwidth() + 18, content.winfo_reqheight() + 8)
    return window
