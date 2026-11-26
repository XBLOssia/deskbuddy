# Prism hardware proof

This experimental sketch displays bundled still images of Diogenes, joins a
2.4 GHz Wi-Fi network, and shows desktop status and timer snapshots. It does
not yet mirror the selected pet, animate, or handle tap input. The phone hotspot
and astronaut demo are not part of this firmware.

The first physical board was tested with an ESP32-S3, 8 MB PSRAM and a 16 MB
flash setting on COM3. The image colors and mirrored rotation 6 were confirmed
through the prism. The device joined a router, and its IP responded after a
restart. A paired desktop status command was accepted and an unpaired command
rejected. The user confirmed that the physical status label changes from the
desktop app. The user reports that the timer and status appearances seem to
work and are readable at desk distance; the status colors are harder to tell
apart from farther away. Longer-term Wi-Fi reliability remains untested. This
is a proof, not a finished firmware release.

## Build and upload

The local build used Arduino ESP32 3.3.7, LovyanGFX 1.2.19 and the
`esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi` board options. Generate the image
header first with `python firmware/prism_test/make_pet.py` (requires Pillow), then compile and
upload `firmware/prism_test` with a USB data cable. This replaces the board's
existing firmware. The image header is generated from the bundled artwork and
is not checked in.

On this PC the project's isolated Arduino configuration is at
`.local/arduino-cli.yaml`; it is separate from the IDE's own configuration.
The display configuration is adapted from the MIT-licensed
[joebentham/desk-buddy](https://github.com/joebentham/desk-buddy).

## Setup and orientation

Run `python firmware/prism_test/setup_prism.py`, with pyserial installed, and
enter the serial port, Wi-Fi name and password in the local window. The current
project installation of pyserial is in `.local/hardware-tools`. The device
saves credentials after a successful connection and reconnects on startup.
Credentials are stored on the device in its preferences; do not expose them in
logs or commit them. Check connection again after allowing time for startup.

The same window selects one of four mirrored display rotations. A selected
rotation is saved on the prism and survives restart. The "Current upright
position" option corresponds to the physical orientation tested here; other
placements should be checked visually. Orientation is not yet integrated into
the desktop app. USB is still needed for this setup utility.

## Paired desktop link

After setting up Wi-Fi, run `python firmware/prism_test/pair_prism.py <device-ip>`
with the USB cable connected. This saves a random pairing key on the prism and
in the ignored local file `.local/prism.json`. Start the desktop app afterward;
it reports connection status and sends state and timer snapshots, with a
heartbeat at least every five seconds. Restart the desktop app after updating
the firmware and app together, since the timer uses the newer V2 protocol.
AI and name signals are simulations and carry `TEST` labels. If heartbeats
stop, the prism changes its label to `OFFLINE` after 20 seconds and hides the
last timer. Timer and artwork remain independent so attention can be shown
while the timer continues.

The experimental TCP link uses a key, but does not encrypt traffic. Use it on
a trusted local network; do not forward port 4210 to the internet. If the
device receives a different address, pair again using the new address. A
router reservation or automatic discovery can be added later.
