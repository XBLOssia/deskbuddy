"""Work-area sizing and keyboard navigation shared by the desktop windows."""

import ctypes
from ctypes import wintypes
import tkinter as tk
from tkinter import ttk


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def fit_window(window, width, height, min_width=320, min_height=180):
    """Set the initial client size, allowing room for the taskbar and title bar."""
    left, top = 0, 0
    right, bottom = window.winfo_screenwidth(), window.winfo_screenheight()
    windows = window.tk.call("tk", "windowingsystem") == "win32"
    if windows:
        owner = window.master.winfo_toplevel() if window.master is not None else window
        user32 = ctypes.windll.user32
        monitor_from_window = user32.MonitorFromWindow
        monitor_from_window.argtypes = (wintypes.HWND, wintypes.DWORD)
        monitor_from_window.restype = wintypes.HMONITOR
        get_monitor_info = user32.GetMonitorInfoW
        get_monitor_info.argtypes = (wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo))
        get_monitor_info.restype = wintypes.BOOL
        info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
        if get_monitor_info(monitor_from_window(owner.winfo_id(), 2), ctypes.byref(info)):
            left, top, right, bottom = info.work.left, info.work.top, info.work.right, info.work.bottom
    scale = window.winfo_fpixels("1i") / 96
    width = min(width, max(1, right - left - round(24 * scale)))
    height = min(height, max(1, bottom - top - round(80 * scale)))
    window.minsize(min(min_width, width), min(min_height, height))
    if windows:
        # Tk treats a leading minus as an offset from the far edge. Explicit
        # plus signs keep these absolute even for monitors left of the primary.
        x = left + (right - left - width) // 2
        y = top + max(0, (bottom - top - height - round(56 * scale)) // 2)
        window.geometry(f"{width}x{height}+{x}+{y}")
    else:
        window.geometry(f"{width}x{height}")


def maximize_or_restore(window):
    if window.tk.call("tk", "windowingsystem") == "x11":
        window.attributes("-zoomed", not window.attributes("-zoomed"))
    else:
        window.state("normal" if window.state() == "zoomed" else "zoomed")


class ScrollPane(ttk.Frame):
    def __init__(self, window, *, background=None, min_content_width=None):
        super().__init__(window)
        self.pack(fill="both", expand=True)
        self.content = None
        self.min_content_width = min_content_width
        if background is None:
            background = ttk.Style(window).lookup("TFrame", "background")
        self.canvas = tk.Canvas(self, bg=background, highlightthickness=0, takefocus=False)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        self.horizontal = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.horizontal.grid(row=1, column=0, sticky="ew")
        self.horizontal.grid_remove()
        self.canvas.configure(yscrollcommand=vertical.set, xscrollcommand=self.horizontal.set)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.canvas.bind("<Configure>", self.resize_content)
        window.bind("<MouseWheel>", self.scroll_wheel, add="+")
        for key, direction in (("<Prior>", -1), ("<Next>", 1)):
            window.bind(key, lambda event, step=direction: self.scroll_page(step), add="+")
        window.bind("<FocusIn>", self.reveal_focus, add="+")

    def set_content(self, content):
        self.content = content
        self.item = self.canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", self.resize_content)

    def resize_content(self, event=None):
        if self.content is None:
            return
        available = self.canvas.winfo_width()
        minimum = self.min_content_width or self.content.winfo_reqwidth()
        self.canvas.itemconfigure(self.item, width=max(available, minimum))
        self.canvas.configure(scrollregion=self.canvas.bbox(self.item))
        if available < minimum:
            self.horizontal.grid()
        else:
            self.horizontal.grid_remove()

    def scroll_wheel(self, event):
        self.canvas.yview_scroll(-int(event.delta / 40), "units")

    def scroll_page(self, direction):
        self.canvas.yview_scroll(direction, "pages")
        return "break"

    def jump_to(self, widget):
        self.update_idletasks()
        box = self.canvas.bbox(self.item)
        x = widget.winfo_rootx() - self.content.winfo_rootx()
        y = widget.winfo_rooty() - self.content.winfo_rooty()
        self.canvas.xview_moveto(x / max(1, box[2]))
        self.canvas.yview_moveto(y / max(1, box[3]))
        widget.focus_set()

    def reveal_focus(self, event):
        widget = event.widget
        if not isinstance(widget, tk.Widget) or isinstance(widget, (tk.Frame, ttk.Frame)):
            return
        ancestor = widget
        while ancestor is not None and ancestor != self.content:
            ancestor = ancestor.master
        if ancestor is None:
            return
        # Alerts and timer controls can change size just before focus moves.
        self.update_idletasks()
        if not widget.winfo_viewable():
            return
        box = self.canvas.bbox(self.item)
        if not box:
            return
        x = widget.winfo_rootx() - self.canvas.winfo_rootx()
        y = widget.winfo_rooty() - self.canvas.winfo_rooty()
        for start, size, viewport, extent, position, move in (
            (x, widget.winfo_width(), self.canvas.winfo_width(), box[2], self.canvas.canvasx, self.canvas.xview_moveto),
            (y, widget.winfo_height(), self.canvas.winfo_height(), box[3], self.canvas.canvasy, self.canvas.yview_moveto),
        ):
            if start < 0 or start + size > viewport:
                offset = start - 3 if start < 0 or size > viewport else start + size - viewport + 3
                move((position(0) + offset) / max(1, extent))
