"""Pair the local desktop to a prism over USB; no Wi-Fi password needed."""
import argparse
import ipaddress
import json
import secrets
import sys
import time
from pathlib import Path

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / '.local' / 'hardware-tools'))
import serial

parser = argparse.ArgumentParser()
parser.add_argument('host', type=ipaddress.ip_address)
parser.add_argument('--port', default='COM3')
args = parser.parse_args()
key = secrets.token_hex(16)
with serial.Serial(args.port, 115200, timeout=1, write_timeout=2) as device:
    time.sleep(2)
    device.reset_input_buffer()
    device.write(('K ' + key + '\n').encode('ascii'))
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        response = device.readline().decode('utf-8', errors='replace').strip()
        if response.startswith(('OK ', 'ERR ')):
            break
    else:
        raise SystemExit('No response from the prism; check USB and the serial port.')
    if response != 'OK paired':
        raise SystemExit('The prism did not accept pairing.')
target = repo / '.local' / 'prism.json'
temporary = target.with_suffix('.tmp')
temporary.write_text(json.dumps({'host': str(args.host), 'key': key}), encoding='utf-8')
temporary.replace(target)
print('Prism paired for local network output.')
