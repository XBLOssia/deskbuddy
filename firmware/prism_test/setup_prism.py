"""Local USB setup for the experimental prism firmware."""
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '.local' / 'hardware-tools'))
import serial

root = tk.Tk()
root.title('Desk Buddy — Prism setup')
root.geometry('520x360')
root.minsize(480, 340)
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

def perform(line):
    global busy
    if busy:
        return
    busy = True
    port_name = port.get()
    def finished(answer):
        global busy
        busy = False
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
root.mainloop()
