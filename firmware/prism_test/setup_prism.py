"""Local USB setup for the experimental prism firmware."""
import sys
import re
import json
import socket
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from deskbuddy.paths import data_root
try:
    import serial
except ModuleNotFoundError as exc:
    if exc.name != 'serial' or getattr(sys, 'frozen', False):
        raise
    sys.path.append(str(data_root() / '.local' / 'hardware-tools'))
    import serial
from deskbuddy.network_config import validate_static, validate_trial_address
from deskbuddy.prism import load_pairing
from deskbuddy.prism_update import FirmwareUpdateError, check_setup_firmware, usb_error, usb_reply
from deskbuddy.window_layout import ScrollPane, fit_window

def open_prism_setup(parent=None, local_dir=None, *, name="Prism", usb_port="COM3", expected_mac="",
                     allow_network_trial=True, on_address_changed=None):
    local_dir = Path(local_dir) if local_dir is not None else data_root() / '.local'
    root = tk.Toplevel(parent) if parent is not None else tk.Tk()
    root.title(f'Desk Buddy — {name} setup')
    page = ScrollPane(root)
    frame = ttk.Frame(page.canvas, padding=20)
    page.set_content(frame)
    ttk.Label(frame, text='Connect the prism to your router', font=('Segoe UI', 14, 'bold')).pack(anchor='w')
    ttk.Label(frame, text='Use a 2.4 GHz network. Details are sent over USB.').pack(anchor='w', pady=(4, 12))
    form = ttk.Frame(frame)
    form.pack(fill='x')
    port = tk.StringVar(value=usb_port)
    ssid = tk.StringVar()
    password = tk.StringVar()
    for row, (title, var, secret) in enumerate((('USB port', port, False), ('Wi-Fi name', ssid, False), ('Wi-Fi password', password, True))):
        ttk.Label(form, text=title).grid(row=row, column=0, sticky='w', pady=4)
        ttk.Entry(form, textvariable=var, show='•' if secret else '').grid(row=row, column=1, sticky='ew', padx=(12, 0), pady=4)
    form.columnconfigure(1, weight=1)
    status = tk.StringVar(value='Ready. Keep the USB cable connected.')
    ttk.Label(frame, textvariable=status, wraplength=470).pack(anchor='w', pady=(12, 6))
    busy = False

    def check_usb_identity(board):
        if expected_mac:
            board.write(b'M\n')
            if usb_reply(board).upper() != b'OK ' + expected_mac.encode('ascii'):
                raise FirmwareUpdateError(f'The USB prism does not match {name}. Check the selected port.')

    def perform(line, on_success=None, on_error=None):
        nonlocal busy
        if busy:
            return
        busy = True
        port_name = port.get().strip()
        def finished(answer):
            nonlocal busy
            busy = False
            if on_success and answer.startswith('OK '):
                on_success(answer[3:])
            elif on_error:
                on_error(answer)
            else:
                status.set(answer)
        def work():
            try:
                with serial.Serial(port_name, 115200, timeout=1, write_timeout=2) as board:
                    time.sleep(2)
                    board.reset_input_buffer()
                    if line != 'M':
                        check_usb_identity(board)
                    if line.startswith('W\t'):
                        check_setup_firmware(board)
                    board.write(line.encode('utf-8') + b'\n')
                    timeout = 27 if line.startswith('W\t') or line == 'B' else 4
                    answer = usb_reply(board, timeout).decode('utf-8', errors='replace')
            except (serial.SerialException, OSError, FirmwareUpdateError) as exc:
                answer = usb_error(port_name, exc)
            root.after(0, lambda: finished(answer))
        status.set('Working…')
        threading.Thread(target=work, daemon=True).start()

    def connect():
        name, secret = ssid.get(), password.get()
        if not name or len(name.encode('utf-8')) > 32 or len(secret.encode('utf-8')) > 63 or any(c in name + secret for c in '\t\r\n'):
            status.set('Check the Wi-Fi name and password; tabs and line breaks are not supported.')
            return
        perform('W\t' + name + '\t' + secret)
        password.set('')

    buttons = ttk.Frame(frame)
    buttons.pack(fill='x')
    ttk.Button(buttons, text='Connect to Wi-Fi', command=connect).pack(side='left')
    ttk.Button(buttons, text='Check connection', command=lambda: perform('S')).pack(side='left', padx=8)
    orientation = tk.StringVar(value='Current upright position')
    rotations = {'Current upright position': 2, 'Quarter turn A': 3,
                 'Half turn': 0, 'Quarter turn B': 1}
    ttk.Label(frame, text='Display orientation (saved on the prism)').pack(anchor='w', pady=(16, 2))
    orient_row = ttk.Frame(frame)
    orient_row.pack(fill='x')
    ttk.Combobox(orient_row, textvariable=orientation, values=list(rotations), state='readonly').pack(side='left', fill='x', expand=True)
    ttk.Button(orient_row, text='Apply', command=lambda: perform(f'R {rotations[orientation.get()]}')).pack(side='left', padx=(8, 0))

    ttk.Label(frame, text='Prism Wi-Fi MAC address').pack(anchor='w', pady=(16, 2))
    mac = tk.StringVar()
    mac_row = ttk.Frame(frame)
    mac_row.pack(fill='x')
    ttk.Entry(mac_row, textvariable=mac, state='readonly').pack(side='left', fill='x', expand=True)

    def show_mac(value):
        if not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', value):
            mac.set('')
            status.set('The prism returned an invalid Wi-Fi MAC address.')
            return
        mac.set(value.upper())
        status.set('Wi-Fi MAC read from the prism.')

    def copy_mac():
        if mac.get():
            root.clipboard_clear()
            root.clipboard_append(mac.get())
            status.set('Wi-Fi MAC copied to clipboard.')
        else:
            status.set('Read the Wi-Fi MAC first.')

    ttk.Button(mac_row, text='Read', command=lambda: perform('M', show_mac)).pack(side='left', padx=(8, 0))
    ttk.Button(mac_row, text='Copy', command=copy_mac).pack(side='left', padx=(8, 0))

    def open_ip_settings():
        window = tk.Toplevel(root)
        window.title('Prism IP settings')
        page = ScrollPane(window)
        content = ttk.Frame(page.canvas, padding=16)
        page.set_content(content)
        ttk.Label(content, text='Use an unused or reserved address on your network.', wraplength=420).grid(row=0, column=0, columnspan=2, sticky='w')
        mode = tk.StringVar(value='DHCP')
        ttk.Radiobutton(content, text='Automatic (DHCP)', variable=mode, value='DHCP').grid(row=1, column=0, sticky='w', pady=(8, 0))
        ttk.Radiobutton(content, text='Static IPv4', variable=mode, value='Static').grid(row=1, column=1, sticky='w', pady=(8, 0))
        fields = [tk.StringVar() for _ in range(4)]
        for row, (title, variable) in enumerate(zip(('IP address', 'Subnet mask', 'Gateway', 'DNS server'), fields), 2):
            ttk.Label(content, text=title).grid(row=row, column=0, sticky='w', pady=3)
            ttk.Entry(content, textvariable=variable).grid(row=row, column=1, sticky='ew', padx=(8, 0), pady=3)
        content.columnconfigure(1, weight=1)
        result = tk.StringVar(value='Keep USB connected while applying settings.')
        ttk.Label(content, textvariable=result, wraplength=420).grid(row=6, column=0, columnspan=2, sticky='w', pady=(8, 0))

        def apply_settings():
            nonlocal busy
            if busy:
                return
            try:
                parts = validate_static(*(field.get() for field in fields)) if mode.get() == 'Static' else None
            except ValueError as exc:
                result.set(str(exc))
                return
            pairing_path = local_dir / 'prism.json'
            pairing = load_pairing(pairing_path)
            if not pairing:
                result.set('Pair the prism with this PC first; the trial uses the pairing key to verify the connection.')
                return
            port_name = port.get()
            busy = True
            apply_button.config(state='disabled')
            result.set('Trying network settings; this can take up to a minute…')

            def work():
                answer = 'Network trial failed. Previous settings will be restored.'
                committed = False
                commit_sent = False
                try:
                    with serial.Serial(port_name, 115200, timeout=1, write_timeout=2) as device:
                        time.sleep(2)
                        device.reset_input_buffer()
                        check_usb_identity(device)
                        # Firmware order: address, gateway, mask, DNS.
                        command = 'D' if parts is None else 'A\t' + ','.join((parts[0], parts[2], parts[1], parts[3]))
                        device.write((command + '\n').encode('ascii'))

                        def reply(timeout):
                            return usb_reply(device, timeout).decode('utf-8', errors='replace')

                        response = reply(50)
                        if not response.startswith('OK '):
                            raise OSError(response)
                        new_ip = validate_trial_address(response[3:], parts[0] if parts else None, pairing[0])
                        # Confirm that the endpoint accepts a paired snapshot.
                        with socket.create_connection((new_ip, 4210), timeout=5) as connection:
                            connection.settimeout(5)
                            connection.sendall((pairing[1] + '\tV2\tIDLE\tN\t0\t0\n').encode('ascii'))
                            if connection.recv(16).strip() != b'OK':
                                raise OSError('The paired prism did not confirm the network connection.')
                        commit_sent = True
                        device.write(b'C\n')
                        if reply(8) != 'OK settings saved':
                            raise OSError('The prism did not save the network settings.')
                        committed = True
                    data = json.loads(pairing_path.read_text(encoding='utf-8'))
                    data['host'] = new_ip
                    temp = pairing_path.with_suffix('.tmp')
                    temp.write_text(json.dumps(data), encoding='utf-8')
                    temp.replace(pairing_path)
                    answer = (f'Saved. Prism address: {new_ip}.' if on_address_changed else
                              f'Saved. Prism address: {new_ip}. Restart Desk Buddy to reconnect.')
                except (serial.SerialException, OSError, TimeoutError, ValueError, FirmwareUpdateError) as exc:
                    if committed:
                        answer = f'Saved on prism, but PC pairing could not be updated. Pair again using {new_ip}.'
                    elif commit_sent:
                        answer = 'Save outcome is unknown. Check the prism connection and pair again if needed.'
                    else:
                        answer = f'Could not confirm settings; the prism will revert automatically. {exc}'
                def finished():
                    nonlocal busy
                    busy = False
                    if committed and on_address_changed and answer.startswith('Saved.'):
                        on_address_changed()
                    if window.winfo_exists():
                        apply_button.config(state='normal')
                        result.set(answer)
                root.after(0, finished)

            threading.Thread(target=work, daemon=True).start()

        apply_button = ttk.Button(content, text='Apply and verify', command=apply_settings)
        apply_button.grid(row=7, column=0, sticky='w', pady=(10, 0))
        def restore_dhcp():
            if busy:
                return
            result.set('Restoring DHCP over USB…')
            perform('B', lambda value: result.set(value + '. If the address changed, pair again.'))
        ttk.Button(content, text='Restore DHCP via USB', command=restore_dhcp).grid(row=7, column=1, sticky='e', pady=(10, 0))
        content.update_idletasks()
        fit_window(window, content.winfo_reqwidth() + 24, content.winfo_reqheight() + 12)

    def open_brightness():
        window = tk.Toplevel(root)
        window.title('Prism brightness')
        page = ScrollPane(window)
        content = ttk.Frame(page.canvas, padding=16)
        page.set_content(content)
        ttk.Label(content, text='Brightness (0–100%)').grid(row=0, column=0, sticky='w')
        brightness = tk.StringVar()
        ttk.Spinbox(content, from_=0, to=100, textvariable=brightness, width=8).grid(row=0, column=1, padx=(8, 0), sticky='w')
        result = tk.StringVar(value='Read the current level, or enter a level to save on the prism.')
        ttk.Label(content, textvariable=result, wraplength=420).grid(row=1, column=0, columnspan=3, sticky='w', pady=(8, 0))

        def show_level(value):
            if not window.winfo_exists():
                return
            if not re.fullmatch(r'\d{1,3}', value) or not 0 <= int(value) <= 100:
                result.set('The prism returned an invalid brightness level.')
                return
            brightness.set(str(int(value)))
            result.set(f'Current prism brightness: {int(value)}%. Manual changes are saved.')

        def show_error(message):
            if window.winfo_exists():
                result.set(message)

        def request(command):
            if busy:
                result.set('Wait for the current USB operation to finish.')
                return
            result.set('Communicating with the prism…')
            perform(command, show_level, show_error)

        def apply():
            value = brightness.get().strip()
            if not re.fullmatch(r'[0-9]{1,3}', value) or not 0 <= int(value) <= 100:
                result.set('Enter a whole number from 0 to 100.')
                return
            request(f'BRI {int(value)}')

        ttk.Button(content, text='Read current', command=lambda: request('BR?')).grid(row=2, column=0, sticky='w', pady=(10, 0))
        ttk.Button(content, text='Apply', command=apply).grid(row=2, column=1, padx=8, pady=(10, 0))
        ttk.Button(content, text='Restore 100%', command=lambda: request('BRI RESET')).grid(row=2, column=2, sticky='e', pady=(10, 0))
        ttk.Label(content, text='0% turns the display off. Use Restore 100% over USB to make it visible again.', wraplength=420).grid(row=3, column=0, columnspan=3, sticky='w', pady=(8, 0))
        content.update_idletasks()
        fit_window(window, content.winfo_reqwidth() + 24, content.winfo_reqheight() + 12)

    settings_row = ttk.Frame(frame)
    settings_row.pack(anchor='w', pady=(12, 0))
    if allow_network_trial:
        ttk.Button(settings_row, text='IP settings…', command=open_ip_settings).pack(side='left')
    ttk.Button(settings_row, text='Brightness…', command=open_brightness).pack(side='left', padx=(8, 0))
    frame.update_idletasks()
    fit_window(root, max(520, frame.winfo_reqwidth() + 24), max(450, frame.winfo_reqheight() + 12))
    if parent is None:
        root.mainloop()
    return root


if __name__ == "__main__":
    open_prism_setup()
