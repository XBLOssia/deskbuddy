"""Windows controls for naming and pairing a prism over USB."""

from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import ttk

from .prism_devices import pair_usb_prism
from .prism_update import FirmwareUpdateError, usb_error
from .window_layout import ScrollPane, fit_window


def open_prism_pair(parent, registry, on_added, wifi_setup):
    from firmware.prism_test.setup_prism import serial
    from serial.tools import list_ports

    window = tk.Toplevel(parent)
    window.title("Add a prism")
    window.transient(parent)
    page = ScrollPane(window)
    panel = ttk.Frame(page.canvas, padding=16)
    page.set_content(panel)
    ttk.Label(panel, text="New prisms need Desk Buddy firmware first. Connect by USB, set up Wi-Fi, then pair.",
              wraplength=350).pack(anchor="w")
    name = tk.StringVar(window)
    port = tk.StringVar(window)
    status = tk.StringVar(window)
    ttk.Label(panel, text="Prism name").pack(anchor="w", pady=(8, 0))
    name_entry = ttk.Entry(panel, textvariable=name, width=28)
    name_entry.pack(fill="x")
    ttk.Label(panel, text="USB port").pack(anchor="w", pady=(8, 0))
    row = ttk.Frame(panel)
    row.pack(fill="x")
    picker = ttk.Combobox(row, textvariable=port, width=16)
    picker.pack(side="left")

    def refresh_ports():
        ports = tuple(found.device for found in list_ports.comports())
        picker.configure(values=ports)
        if not port.get() and len(ports) == 1:
            port.set(ports[0])

    refresh = ttk.Button(row, text="Refresh ports", command=refresh_ports)
    refresh.pack(side="left", padx=(6, 0))
    setup = ttk.Button(panel, text="Set up Wi-Fi…", command=lambda: wifi_setup(port.get().strip()))
    setup.pack(anchor="w", pady=(8, 0))
    ttk.Label(panel, textvariable=status, wraplength=350).pack(anchor="w", pady=(6, 0))
    results = Queue()
    busy = False

    def pair():
        nonlocal busy
        if busy:
            return
        try:
            devices = registry.read()
            title = registry.check_name(name.get(), devices)
            usb_port = port.get().strip()
            if not usb_port:
                raise ValueError("Select the new prism's USB port.")
        except (OSError, ValueError) as exc:
            status.set(str(exc))
            return
        busy = True
        controls = (pair_button, setup, refresh, picker, name_entry)
        for control in controls:
            control.state(("disabled",))
        status.set("Checking the USB prism and its Wi-Fi connection…")

        def work():
            try:
                results.put((pair_usb_prism(serial, usb_port, devices), ""))
            except (OSError, FirmwareUpdateError, ValueError) as exc:
                results.put((None, usb_error(usb_port, exc)))

        def complete():
            nonlocal busy
            try:
                pairing, error = results.get_nowait()
            except Empty:
                window.after(80, complete)
                return
            busy = False
            for control in controls:
                control.state(("!disabled",))
            if pairing:
                host, key, mac = pairing
                try:
                    identity = registry.add(title, host, key, usb_port, mac)
                except (OSError, ValueError) as exc:
                    status.set(f"Could not save the pairing. {exc}")
                    return
                on_added(identity)
                window.destroy()
            else:
                status.set(error)

        Thread(target=work, daemon=True).start()
        window.after(80, complete)

    def close():
        if not busy:
            window.destroy()

    buttons = ttk.Frame(panel)
    buttons.pack(anchor="e", pady=(8, 0))
    pair_button = ttk.Button(buttons, text="Pair prism", command=pair)
    pair_button.pack(side="left")
    ttk.Button(buttons, text="Cancel", command=close).pack(side="left", padx=(6, 0))
    window.protocol("WM_DELETE_WINDOW", close)
    window.bind("<Escape>", lambda _: close())
    refresh_ports()
    panel.update_idletasks()
    fit_window(window, panel.winfo_reqwidth() + 22, panel.winfo_reqheight() + 10)
    name_entry.focus_set()
    return window
