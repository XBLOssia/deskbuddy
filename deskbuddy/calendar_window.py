"""Calendar selection and upcoming events in the Windows companion."""

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

from .window_layout import ScrollPane, fit_window


def open_calendar_window(parent, sync):
    window = tk.Toplevel(parent)
    window.title("Google Calendar")
    page = ScrollPane(window)
    content = ttk.Frame(page.canvas, padding=16)
    page.set_content(content)
    content.columnconfigure(0, weight=1)
    status = tk.StringVar()
    ttk.Label(content, textvariable=status, wraplength=480).grid(row=0, column=0, sticky="w")

    def connect():
        path = filedialog.askopenfilename(parent=window, title="Choose a Google OAuth Desktop client",
                                          filetypes=[("OAuth client JSON", "*.json")])
        if path:
            sync.connect(Path(path))

    def disconnect():
        try:
            sync.disconnect()
        except OSError:
            sync.status = "Could not remove the saved Google Calendar connection."

    buttons = ttk.Frame(content)
    buttons.grid(row=1, column=0, sticky="w", pady=(6, 10))
    connect_button = ttk.Button(buttons, text="Connect…", command=connect)
    connect_button.pack(side="left")
    disconnect_button = ttk.Button(buttons, text="Disconnect", command=disconnect)
    disconnect_button.pack(side="left", padx=(6, 0))
    refresh_button = ttk.Button(buttons, text="Refresh calendars", command=sync.refresh_calendars)
    refresh_button.pack(side="left", padx=(6, 0))

    def listbox(row, *, selectmode):
        frame = ttk.Frame(content)
        frame.grid(row=row, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)
        widget = tk.Listbox(frame, height=6, width=53, exportselection=False, selectmode=selectmode)
        widget.grid(row=0, column=0, sticky="ew")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=widget.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        widget.configure(yscrollcommand=scroll.set)
        return widget

    ttk.Label(content, text="Calendars · Space toggles a selection").grid(row=2, column=0, sticky="w")
    calendar_picker = listbox(3, selectmode=tk.MULTIPLE)
    shown_calendars = ()
    keep_after_end = set(sync.keep_after_end)

    notice_settings = ttk.Frame(content)
    notice_settings.grid(row=4, column=0, sticky="ew", pady=(8, 0))
    notice_settings.columnconfigure(0, weight=1)
    ttk.Label(notice_settings, text="Set notice behavior for").grid(row=0, column=0, sticky="w")
    notice_calendar = ttk.Combobox(notice_settings, state="readonly")
    notice_calendar.grid(row=1, column=0, sticky="ew", pady=(3, 4))
    auto_dismiss = tk.BooleanVar(value=True)

    def show_notice_setting(event=None):
        index = notice_calendar.current()
        auto_dismiss.set(index < 0 or shown_calendars[index][0] not in keep_after_end)

    def change_notice_setting():
        index = notice_calendar.current()
        if index >= 0:
            key = shown_calendars[index][0]
            if auto_dismiss.get():
                keep_after_end.discard(key)
            else:
                keep_after_end.add(key)

    notice_calendar.bind("<<ComboboxSelected>>", show_notice_setting)
    dismiss_toggle = ttk.Checkbutton(notice_settings, text="Auto-dismiss at event end",
                                     variable=auto_dismiss, command=change_notice_setting)
    dismiss_toggle.grid(row=2, column=0, sticky="w")

    def apply_calendars():
        try:
            sync.select({shown_calendars[index][0] for index in calendar_picker.curselection()},
                        keep_after_end=keep_after_end)
        except OSError:
            sync.status = "Could not save calendar settings."

    actions = ttk.Frame(content)
    actions.grid(row=5, column=0, sticky="w", pady=7)
    save_button = ttk.Button(actions, text="Save calendars", command=apply_calendars)
    save_button.pack(side="left")
    sync_button = ttk.Button(actions, text="Sync now", command=sync.sync_now)
    sync_button.pack(side="left", padx=(6, 0))
    ttk.Label(content, text="Upcoming timed events · next 24 hours").grid(row=6, column=0, sticky="w", pady=(8, 0))
    upcoming = listbox(7, selectmode=tk.SINGLE)
    shown_events = ()
    refresh_timer = None

    def update():
        nonlocal shown_calendars, shown_events, refresh_timer
        status.set(sync.status)
        connected = sync.credentials is not None
        ready = connected and not sync.busy
        connect_button.configure(state="normal" if not connected and not sync.busy and not sync.unreadable else "disabled")
        disconnect_button.configure(state="normal" if (connected or sync.unreadable) and not sync.busy else "disabled")
        refresh_button.configure(state="normal" if ready else "disabled")
        save_button.configure(state="normal" if ready and sync.calendars else "disabled")
        sync_button.configure(state="normal" if ready and sync.selected else "disabled")
        notice_calendar.configure(state="readonly" if ready and sync.calendars else "disabled")
        dismiss_toggle.configure(state="normal" if ready and sync.calendars else "disabled")
        if not connected:
            keep_after_end.clear()
        choices = tuple(sorted(sync.calendars.items(), key=lambda pair: (pair[1].casefold(), pair[0])))
        if choices != shown_calendars:
            index = notice_calendar.current()
            previous_key = shown_calendars[index][0] if index >= 0 else None
            calendar_picker.delete(0, tk.END)
            names = Counter(title for _, title in choices)
            labels = tuple(title if names[title] == 1 else f"{title} · {key}" for key, title in choices)
            for index, (key, _) in enumerate(choices):
                calendar_picker.insert(tk.END, labels[index])
                if key in sync.selected:
                    calendar_picker.selection_set(index)
            shown_calendars = choices
            notice_calendar.configure(values=labels)
            if choices:
                notice_calendar.current(next((index for index, (key, _) in enumerate(choices)
                                              if key == previous_key), 0))
            else:
                notice_calendar.set("")
            show_notice_setting()
        events = tuple(event for event in sync.events if event.start >= datetime.now(timezone.utc))
        if events != shown_events:
            upcoming.delete(0, tk.END)
            for event in events:
                upcoming.insert(tk.END, f"{event.start.astimezone():%a %I:%M %p}   {event.title}")
            shown_events = events
        refresh_timer = window.after(250, update)

    def close():
        window.after_cancel(refresh_timer)
        window.destroy()

    ttk.Button(content, text="Close", command=close).grid(row=8, column=0, sticky="e", pady=(10, 0))
    window.protocol("WM_DELETE_WINDOW", close)
    sync.refresh_calendars()
    update()
    content.update_idletasks()
    fit_window(window, content.winfo_reqwidth() + 25, content.winfo_reqheight() + 12)
    return window
