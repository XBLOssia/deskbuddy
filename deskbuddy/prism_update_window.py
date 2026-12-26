"""Desktop controls for USB enrollment and wireless prism firmware updates."""

from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .prism import load_pairing
from .prism_update import FirmwareUpdateError, install, provision, read_image, update_key
from .window_layout import ScrollPane, fit_window


def open_prism_update(parent, local_dir, *, name="Prism", usb_port="COM3"):
    window = tk.Toplevel(parent)
    window.title(f"Desk Buddy — {name} firmware")
    page = ScrollPane(window)
    panel = ttk.Frame(page.canvas, padding=16)
    page.set_content(panel)
    pairing = load_pairing(Path(local_dir) / "prism.json")
    port = tk.StringVar(window, usb_port)
    status = tk.StringVar(window)
    messages = Queue()
    busy = False

    ttk.Label(panel, text="Wireless firmware updates", font=("Segoe UI", 13, "bold")).pack(anchor="w")
    ttk.Label(panel, text="Enable once over USB. Future updates use your paired prism’s Wi-Fi.",
              wraplength=365).pack(anchor="w", pady=(5, 10))
    row = ttk.Frame(panel)
    row.pack(fill="x")
    ttk.Label(row, text="USB port").pack(side="left")
    ttk.Entry(row, width=11, textvariable=port).pack(side="left", padx=8)

    def available_key():
        if pairing:
            try:
                return update_key(local_dir, pairing[1])
            except OSError:
                status.set("Desk Buddy could not read the local update setup.")
        return None

    def configure_buttons():
        setup_button.config(state="disabled" if busy or pairing is None else "normal")
        update_button.config(state="normal" if not busy and available_key() else "disabled")

    def drain():
        nonlocal busy
        try:
            while True:
                final, message = messages.get_nowait()
                status.set(message)
                if final:
                    busy = False
                    configure_buttons()
        except Empty:
            pass
        if busy:
            window.after(80, drain)

    def start(action, success, initial):
        nonlocal busy
        if busy:
            return
        busy = True
        configure_buttons()
        status.set(initial)

        def work():
            try:
                action()
            except FirmwareUpdateError as exc:
                messages.put((True, str(exc)))
            except (ImportError, OSError):
                messages.put((True, "Desk Buddy could not complete the update. Check the connection and try again."))
            else:
                messages.put((True, success))

        Thread(target=work, daemon=True).start()
        window.after(80, drain)

    def setup():
        usb_port = port.get().strip()
        if not usb_port:
            status.set("Enter the prism’s USB port.")
            return
        start(lambda: provision(local_dir, pairing[1], usb_port),
              "Wireless updates enabled. You can unplug the USB data cable.",
              "Setting up the update key over USB…")

    def update():
        key = available_key()
        if not key:
            return
        filename = filedialog.askopenfilename(parent=window, title="Choose prism firmware",
                                             filetypes=(("Prism firmware", "*.bin"),))
        if not filename:
            return
        try:
            image = read_image(filename)
        except (OSError, FirmwareUpdateError) as exc:
            status.set(str(exc) if isinstance(exc, FirmwareUpdateError) else "Desk Buddy could not open that firmware file.")
            return
        if messagebox.askyesno("Update the prism?", f"Install {Path(filename).name} over Wi-Fi on {name}? It will restart.",
                               parent=window):
            start(lambda: install(pairing[0], key, image, lambda msg: messages.put((False, msg))),
                  "Firmware updated. The prism restarted and reconnected.", "Connecting to the prism…")

    setup_button = ttk.Button(row, text="Enable over USB", command=setup)
    setup_button.pack(side="left")
    update_button = ttk.Button(panel, text="Choose firmware and update…", command=update)
    update_button.pack(anchor="w", pady=(14, 8))
    ttk.Label(panel, textvariable=status, wraplength=365).pack(anchor="w")

    def close():
        if busy:
            window.bell()
        else:
            window.destroy()

    ttk.Button(panel, text="Close", command=close).pack(anchor="w", pady=(12, 0))
    window.protocol("WM_DELETE_WINDOW", close)
    status.set("Choose a Desk Buddy prism application image." if available_key() else
               "Connect the paired prism by USB to enable updates." if pairing else
               "Pair the prism before setting up wireless updates.")
    configure_buttons()
    fit_window(window, 475, 310, 320, 210)
    return window
