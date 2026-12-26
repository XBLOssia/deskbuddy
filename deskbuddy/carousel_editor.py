"""Keyboard-accessible editor for an ordered sequence of prism layouts."""

import tkinter as tk
from tkinter import ttk

from .carousel import CarouselOptions, CarouselRotation
from .idle_graphs import DEFAULT_DISPLAYS


class CarouselEditor(ttk.Frame):
    def __init__(self, parent, options, activate, preview, edit_rules):
        super().__init__(parent, padding=9)
        self.preview = preview
        self.views = list(options.views)
        self.times = dict(zip(options.views, map(str, options.intervals)))
        self.seconds = options.seconds
        self.rotation = CarouselRotation()
        self.columnconfigure(0, weight=1)
        self.header = ttk.Label(self, text="Select a view to preview or edit it.")
        self.header.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        self.listbox = tk.Listbox(self, exportselection=False, width=22, height=8, activestyle="dotbox")
        self.listbox.grid(row=1, column=0, rowspan=4, sticky="nsew")
        self.listbox.bind("<<ListboxSelect>>", self.select)
        self.listbox.bind("<Alt-Up>", lambda _: self.move(-1))
        self.listbox.bind("<Alt-Down>", lambda _: self.move(1))
        self.listbox.bind("<Delete>", lambda _: self.remove())
        self.add_button = ttk.Menubutton(self, text="Add view")
        self.menu = tk.Menu(self.add_button, tearoff=False)
        self.add_button.configure(menu=self.menu)
        self.add_button.grid(row=1, column=1, padx=(6, 0), sticky="ew")
        for i, (label, command) in enumerate((("Move up", lambda: self.move(-1)),
                                              ("Move down", lambda: self.move(1)), ("Remove", self.remove)), 2):
            ttk.Button(self, text=label, command=command).grid(row=i, column=1, sticky="ew", padx=(6, 0))
        timing = ttk.Frame(self)
        timing.grid(row=5, column=0, columnspan=2, sticky="ew", pady=8)
        ttk.Label(timing, text="Seconds").pack(side="left")
        self.duration = tk.StringVar(self)
        ttk.Spinbox(timing, from_=5, to=300, width=5, textvariable=self.duration).pack(side="left", padx=5)
        ttk.Button(timing, text="Apply to all", command=self.apply_all).pack(side="left")
        self.duration.trace_add("write", self.change_time)
        self.use = ttk.Button(self, text="Use carousel", command=activate)
        self.use.grid(row=6, column=0, sticky="w")
        ttk.Button(self, text="Next preview", command=self.advance).grid(row=6, column=1, sticky="e")
        if edit_rules:
            ttk.Button(self, text="Shared alert rules…", command=edit_rules).grid(
                row=7, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.refresh(0)

    def index(self):
        return (self.listbox.curselection() or (0,))[0]

    def label(self, key):
        name = "Clock overlay" if key == "overlay" else DEFAULT_DISPLAYS[key]
        return f"{name}   ·   {self.times[key]}s"

    def refresh(self, index):
        self.menu.delete(0, "end")
        for key, title in DEFAULT_DISPLAYS.items():
            if key not in self.views:
                self.menu.add_command(label=title, command=lambda k=key: self.add(k))
        self.add_button.state(("disabled" if len(self.views) == len(DEFAULT_DISPLAYS) else "!disabled",))
        self.listbox.delete(0, "end")
        for key in self.views:
            self.listbox.insert("end", self.label(key))
        self.listbox.selection_set(index)
        self.listbox.activate(index)
        self.listbox.see(index)
        self.duration.set(self.times[self.views[index]])

    def select(self, event=None):
        index = self.index()
        self.duration.set(self.times[self.views[index]])
        self.rotation.index, self.rotation.elapsed = index, 0
        self.preview()

    def move(self, step):
        index = self.index()
        if 0 <= index + step < len(self.views):
            self.views.insert(index + step, self.views.pop(index))
            self.refresh(index + step)
            self.preview()
        return "break"

    def add(self, key):
        if key not in self.views:
            self.views.append(key)
            self.times[key] = str(self.seconds)
            self.refresh(len(self.views) - 1)
            self.preview()

    def remove(self):
        if len(self.views) <= 2:
            self.header.configure(text="Keep at least two views.")
        else:
            i = self.index()
            self.views.pop(i)
            self.header.configure(text="Select a view to preview or edit it.")
            self.refresh(min(i, len(self.views) - 1))
            self.preview()
        return "break"

    def change_time(self, *_):
        i = self.index()
        key = self.views[i]
        if self.times[key] != self.duration.get():
            self.times[key] = self.duration.get()
            self.listbox.delete(i)
            self.listbox.insert(i, self.label(key))
            self.listbox.selection_set(i)
            self.listbox.activate(i)

    def apply_all(self):
        value = self.duration.get()
        if value.isascii() and value.isdigit() and len(value) <= 3 and 5 <= int(value) <= 300:
            self.seconds = int(value)
            self.times = dict.fromkeys(self.views, value)
            self.refresh(self.index())
        else:
            self.header.configure(text="Enter 5–300 seconds.")

    def options(self, enabled):
        values = tuple(int(t) if t.isascii() and t.isdigit() and len(t) <= 3 else 0
                       for t in (self.times[k] for k in self.views))
        return CarouselOptions(enabled, tuple(self.views), self.seconds,
                               () if all(n == self.seconds for n in values) else values)

    def advance(self):
        self.preview()
        self.rotation.advance()
