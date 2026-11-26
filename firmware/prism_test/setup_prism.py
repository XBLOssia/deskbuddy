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

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '.local' / 'hardware-tools'))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import serial
from deskbuddy.network_config import validate_static
from deskbuddy.prism import load_pairing

root = tk.Tk()
root.title('Desk Buddy — Prism setup')
root.geometry('520x450')
root.minsize(480, 430)
frame = ttk.Frame(root, padding=20)
frame.pack(fill='both', expand=True)
ttk.Label(frame, text='Connect the prism to your router', font=('Segoe UI', 14, 'bold')).pack(anchor='w')
ttk.Label(frame, text='Use a 2.4 GHz network. Details are sent over USB.').pack(anchor='w', pady=(4, 12))
form = ttk.Frame(frame)
form.pack(fill='x')
port = tk.StringVar(value='COM3')
ssid = tk.StringVar()
password = tk.StringVar()
for row, (title, var, secret) in enumerate((('USB port', port, False), ('Wi-Fi name', ssid, False), ('Wi-Fi password', password, True))):
    ttk.Label(form, text=title).grid(row=row, column=0, sticky='w', pady=4)
    ttk.Entry(form, textvariable=var, show='•' if secret else '').grid(row=row, column=1, sticky='ew', padx=(12, 0), pady=4)
form.columnconfigure(1, weight=1)
status = tk.StringVar(value='Ready. Keep the USB cable connected.')
ttk.Label(frame, textvariable=status, wraplength=470).pack(anchor='w', pady=(12, 6))
busy = False

def perform(line, on_success=None):
    global busy
    if busy:
        return
    busy = True
    port_name = port.get()
    def finished(answer):
        global busy
        busy = False
        if on_success and answer.startswith('OK '):
            on_success(answer[3:])
        else:
            status.set(answer)
    def work():
        try:
            with serial.Serial(port_name, 115200, timeout=1, write_timeout=2) as board:
                time.sleep(2)
                board.reset_input_buffer()
                board.write(line.encode('utf-8') + b'\n')
                deadline = time.monotonic() + 27
                answer = ''
                while time.monotonic() < deadline:
                    answer = board.readline().decode('utf-8', errors='replace').strip()
                    if answer.startswith(('OK ', 'ERR ')):
                        break
                else:
                    answer = 'No response. Check the USB cable and port.'
        except (serial.SerialException, OSError) as exc:
            answer = f'USB connection failed: {exc}'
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
    content = ttk.Frame(window, padding=16)
    content.pack(fill='both', expand=True)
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
        global busy
        if busy:
            return
        try:
            parts = validate_static(*(field.get() for field in fields)) if mode.get() == 'Static' else None
        except ValueError as exc:
            result.set(str(exc))
            return
        pairing_path = Path(__file__).resolve().parents[2] / '.local' / 'prism.json'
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
                    # Firmware order: address, gateway, mask, DNS.
                    command = 'D' if parts is None else 'A\t' + ','.join((parts[0], parts[2], parts[1], parts[3]))
                    device.write((command + '\n').encode('ascii'))

                    def reply(timeout):
                        deadline = time.monotonic() + timeout
                        while time.monotonic() < deadline:
                            line = device.readline().decode('utf-8', errors='replace').strip()
                            if line.startswith(('OK ', 'ERR ')):
                                return line
                        raise TimeoutError('The prism did not respond.')

                    response = reply(50)
                    if not response.startswith('OK '):
                        raise OSError(response)
                    new_ip = response[3:]
                    if parts is not None and new_ip != parts[0]:
                        raise OSError('The prism reported an unexpected address.')
                    # The key binds the network response to the paired prism.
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
                answer = f'Saved. Prism address: {new_ip}. Restart Desk Buddy to reconnect.'
            except (serial.SerialException, OSError, TimeoutError, ValueError) as exc:
                if committed:
                    answer = f'Saved on prism, but PC pairing could not be updated. Pair again using {new_ip}.'
                elif commit_sent:
                    answer = 'Save outcome is unknown. Check the prism connection and pair again if needed.'
                else:
                    answer = f'Could not confirm settings; the prism will revert automatically. {exc}'
            def finished():
                global busy
                busy = False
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

ttk.Button(frame, text='IP settings…', command=open_ip_settings).pack(anchor='w', pady=(12, 0))
root.update_idletasks()
root.geometry(f'{max(520, root.winfo_reqwidth())}x{max(450, root.winfo_reqheight())}')
root.mainloop()
