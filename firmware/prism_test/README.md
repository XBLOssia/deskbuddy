# Prism hardware proof

This experimental sketch displays Diogenes, Original robot or enlarged status
motifs, joins a 2.4 GHz Wi-Fi network, and shows desktop status and timer snapshots.
It supports bundled artwork and configurable motion. The phone hotspot and astronaut
demo are outside this firmware's scope.

The first physical board was tested with an ESP32-S3, 8 MB PSRAM and a 16 MB
flash setting on COM3. The image colors and mirrored rotation 6 were confirmed
through the prism. The device joined a router, and its IP responded after a
restart. A paired desktop status command was accepted and an unpaired command
rejected. The user confirmed that the physical status label changes from the
desktop app. The user reports that the timer and status appearances seem to
work and are readable at desk distance; the status colors are harder to tell
apart from farther away. Longer-term Wi-Fi reliability remains untested. This
is a proof, not a finished firmware release.

The companion's **Character / Symbol** selector changes the preview and the
prism view together. The existing `SYMBOLS` command selects both the character
and the symbol pack. `CAPS ROBOT` returns `OK ROBOT` on boards that draw the
original robot character. The firmware draws its shapes directly to conserve
flash space. Symbol mode uses tiles based on the pot or the robot face.
The same 52×52 pixel sprites are scaled without
interpolation in the preview and on the prism. The 208×208 tiles leave room
for the status and timer. The device retained a symbol selection across
restart. The redrawn tiles still need a viewing-distance check.

The firmware shows **NAME ALERT** for microphone detections and
**NAME TEST** for visual tests. Older firmware with alert-count support
shows the pending count for a real name alert.

**INPUT NEEDED** marks a live structured Codex question. It uses the
attention artwork. **INPUT TEST** remains available for simulated activity.

**CALENDAR TEST** shows the simulated calendar notice using the attention
artwork. Older firmware with alert-count support still displays its pending
count. The companion checks for the label before it sends it.

**Pulse by default for names and timers** adds a repeated double pulse for
name alerts and a slower brightness cycle for timer completion.
The option starts off. Pulses run while the alert is at the front of the
queue. Acknowledging the alert reveals the next one. Pulses stay at or below
the current manual or scheduled brightness, including 0%.

The desktop also supports [per-room alert rules](../../docs/PROTOTYPE.md#routing-sources-and-alerts-by-room).
Boards answering `OK FLASH` to `CAPS FLASH` accept pulse flag 2 for a repeating
notice or 3 and 4 for two gentle dips over 2.4 seconds. Alternating 3 and 4
restarts the effect for consecutive alerts with the same label. Heartbeats
reuse the current flag. In the separate countdown field, 3 requests a brief
pulsing completion, 4 a brief steady completion and 5 a silent completion
without taking over the screen. Legacy 0 and 1 retain their original meanings.

## Build and upload

The local build used Arduino ESP32 3.3.7, LovyanGFX 1.2.19 and the
`esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi` board options. Generate the image
header first with `python firmware/prism_test/make_pet.py` (requires Pillow), then compile and
upload `firmware/prism_test` with a USB data cable. This replaces the board's
existing firmware. The image header is generated from the bundled artwork and
is not checked in. To regenerate the checked-in square sprites after changing
their drawing, run `python firmware/prism_test/draw_symbols.py` before building
the header.
Use `python firmware/prism_test/draw_usage.py` to redraw the **Be back later**
strips and the shared portrait motion layer. The character artwork uses Georgia Bold for the sign. Set
`DESKBUDDY_SIGN_FONT` to its font file on systems without the Windows font path.

On this PC the project's isolated Arduino configuration is at
`.local/arduino-cli.yaml`; it is separate from the IDE's own configuration.
The display configuration is adapted from the MIT-licensed
[joebentham/desk-buddy](https://github.com/joebentham/desk-buddy).

After the first USB install, enable wireless updates from **Prisms → Prism firmware…** while the paired prism is still on USB. Use the compiled application
`prism_test.ino.bin` for Wi-Fi updates. The updater uses its own secret enrolled
over USB, authenticates each install with a fresh challenge, and verifies the
image before selecting the inactive application slot for the next boot.
The previous firmware can remain bootable for rollback, and the new firmware
confirms its first boot after the display starts and Wi-Fi reconnects. Keep
the USB connection available for recovery if the prism cannot come online.
[Espressif OTA and rollback](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/api-reference/system/ota.html)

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

**Brightness…** reads and saves a manual level from 0–100% on the prism. The
saved setting is applied at startup. At 0%, use **Restore 100%** in this USB
setup window to bring it back; the display is not needed for recovery. The
physical device accepted 30%, 0% and 100% commands, retained 0% across a
restart, and accepted paired Wi-Fi commands while set to 0%. The user confirmed
that an intermediate level and 0% worked on the original linear scale. The
current gamma-2 curve spreads the adjustment more evenly to the eye; existing
intermediate settings may appear dimmer. Its visual feel still needs review.
The desktop companion also has an optional fixed-time brightness schedule;
see below.

## Brightness schedule

In the desktop app, open **Brightness schedule…**, enable the schedule, and
choose fixed local times or sunrise/sunset, an IANA time zone and two 0–100%
levels. Sunrise/sunset also needs latitude and longitude in decimal degrees.
The location is saved locally and solar times are calculated on the PC, not
sent to the prism or looked up online. Brightness changes are observable on
the unencrypted local link. For sunrise/sunset the PC needs Astral 3.2:
`python -m pip install --target .local/solar-tools astral==3.2`.

The companion must be running to apply transitions. The prism retains its last
level while disconnected. A USB manual brightness change overrides the current
period until the next transition or a schedule edit, including across a prism
restart. Turning the schedule off restores the saved manual brightness. In a
daylight-saving gap, a transition occurs at the first valid local minute; in a
repeated hour, it occurs at the first occurrence.

IANA time-zone data must be available to Python. On Windows, install the
`tzdata` package in your Python environment, or for an isolated local install
run `python -m pip install --target .local/timezone-tools tzdata`. If a sunrise
or sunset cannot be computed, such as during a polar day or night, the app
reports that it is holding the last brightness and periodically retries. The
physical device accepted schedule commands and USB override tests. The user
reports that the solar mode appears to work; an actual after-sundown transition
and extended offline/sleep behavior still need verification.

The setup window can also read the prism's Wi-Fi MAC address over USB and copy
it to the clipboard. It does not upload or publish the address. The MAC
diagnostic returned a valid non-placeholder address on the test board; GUI
clipboard behavior remains to be checked interactively.

**IP settings…** offers DHCP or a static IPv4 address, subnet mask, gateway and
DNS. Select a genuinely unused address outside the router's DHCP pool, or
reserve it for the device in the router; this utility cannot establish that an
address is free. Static values are validated and tried temporarily. The PC
must reach the paired prism before the device saves them. An unconfirmed trial
reverts automatically after 45 seconds; use **Restore DHCP via USB** for
recovery without a pairing file. After a confirmed change, the local pairing
address is updated; restart Desk Buddy so it reconnects at the new address. If
the update to the PC file fails, pair again using the new address. Changing to
a different Wi-Fi network can require new IP settings.

On the physical test board, invalid settings were rejected, DHCP was confirmed
over Wi-Fi, USB DHCP recovery succeeded, and an unconfirmed trial expired and
reconnected. The user configured a static address on their router network;
the paired desktop reached the prism at that address before and after a device
restart. Validation and pairing do not detect every possible address conflict.

## Paired desktop link

Install the firmware on each new board over USB before pairing. The setup
window checks for the Desk Buddy firmware reply before sending Wi-Fi details.
An uninterrupted stream from the factory demo now ends the attempt and
releases the port. Close Arduino Serial Monitor before using the same port.

In the desktop app, open **Prisms → Add prism…**, name the prism,
and select its USB port. Use **Set up Wi‑Fi…** if needed, then pair from the
same window. The connection is checked on the local network before the new
prism joins the list. Existing pairings from `pair_prism.py` are reused.
The desktop sends each prism its own state and timer snapshots, with a
heartbeat every five seconds while the link is healthy. After a failed
exchange, the companion waits five seconds before retrying. On reconnect it
checks capabilities again and sends the latest state. Restart the companion
after flashing so it detects the firmware's capabilities. On count-capable
firmware, the footer displays the total pending alerts when there is a notice
to acknowledge.
The count includes the current notice, groups repeats, and displays
`99+ ALERTS` at 100 or more. Older companions and firmware still exchange
status and timer updates.

Keep the companion and prism on a trusted local network. The display link
sends the pairing key and display state in plaintext. Live alert packets
carry status and counts without question text, recognized names or audio.

Simulated AI and name signals carry `TEST` labels. If heartbeats stop, the
prism clears the desktop's alerts and switches to `OFFLINE` after 20 seconds.
An armed countdown continues on the powered prism. By default, `TIMER DONE`
stays visible after expiry. A brief completion returns to the previous view
after 2.4 seconds. A suppressed completion leaves that view in place.
With the desktop disconnected, the last graph or clock shows the Offline
indicator until the link returns. The board retains the completed run in
memory for reconciliation even when the notice is hidden. After a prism
restart, the desktop sends any active countdown again on reconnect.

Firmware that replies `OK V9` to `CAPS TIMER` accepts V8 snapshots with four
additional fields in V9. These carry the countdown run ID, remaining
milliseconds, total milliseconds, and timer pulse setting. Repeated snapshots
of the same run can shorten the local deadline as time passes. A snapshot for
a finished, paused, reset, or count-up timer clears the local countdown.
`OK DONE` on a running-countdown snapshot reports that same run's completion
to the desktop. USB `TIMER?` reports `ARMED`, `DONE`, or `NONE` and seconds.

Current firmware labels the local Codex pilot's activity as `CODEX WORKING`,
`CODEX READY`, or `CODEX INTERRUPTED`. These use the existing status artwork
and work alongside the timer and alert count.

Firmware advertising `CAPS USAGE` → `OK USAGE` also accepts the usage warning
and closed labels, with separate test labels. Firmware advertising
`CAPS RECOVERY` → `OK RECOVERY` also recognizes `WORKING / USAGE OUT`,
`WORKING / OUT TEST`, `USAGE RESTORED`, and `RECOVERY TEST`. Closure uses the
red Idle or Working art. Recovery uses the original blue animation in reverse.
The motion flag plays each transition once. Character and symbol views hold
their final pose while the label is active. Usage updates carry a state label without account
identifiers or remaining percentages. USB `USAGE?` reports the current
zero-based animation frame and the total frame count. USB `USAGEDRAW?`
reports the usage animation frame drawn successfully by the display driver.

Firmware advertising `CAPS LOW` → `OK LOW` paints the Idle spiral and Working
bands red in both character and symbol views during a usage warning.
`WORKING / USAGE LOW` and `WORKING / LOW TEST` carry the Working warning.
USB `LOWDRAW?` reports the red artwork most recently drawn by the display
driver, including its view and activity.
To regenerate the red variants, run `python firmware/prism_test/draw_low_usage.py`
before generating the image header.

`CAPS LOOP` → `OK V11` adds a motion flag after the V10 load field. When
**Gentle animation** is enabled, the firmware alternates two character poses
for Idle, Working, and persistent alerts. In Symbol view, the motif moves
through three poses inside a fixed tile. Red usage warnings use the
corresponding Idle or Working rhythm. The display changes poses between
snapshots and keeps badges and the footer visible. USB `MOTIONDRAW?` reports
the view and drawn frame, from 0 to 1 for Character and 0 to 2 for Symbol.
The pulse and usage-transition flag is separate.

Firmware advertising `CAPS HEALTH` → `OK HEALTH` accepts `NO INTERNET`,
`CODEX OFFLINE`, and `SERVICE OFFLINE`. Both display modes use the same stock
icons and keep the timer and unread badge visible. Loss of the desktop heartbeat
uses the Wi-Fi icon with `OFFLINE`. An armed countdown still displays its own
time and completion while the desktop is unreachable.

`CAPS COMFY` → `OK V12` adds the ComfyUI state labels and appends the queue
count to the V11 snapshot. The cyan **Q** badge in the upper left shows queued
jobs independently of pending alerts. USB `QUEUEDRAW?` reports the count the
display drew. The count uses 100 as the `99+` sentinel.

`CAPS SOURCE` → `OK V13` adds `LM STUDIO OFFLINE` and one decimal field after
the V12 queue count. Bits 0–3 indicate internet, Codex, ComfyUI and LM Studio
outage badges respectively. Bits 4–5 select the temporary pet (0 shared,
1 robot, 2 Diogenes). Values outside 0–47 are rejected. These choices clear
on link timeout or an older snapshot and do not write to preferences.
USB `SOURCE?` reports the flags and whether robot status art is selected.

`CAPS LOAD` → `OK V10` adds the CPU and GPU lights. V10 appends one digit to the
V9 snapshot. Bits 1, 2 and 4 represent total CPU, one logical processor, and
GPU load. `0` clears the lights. The prism draws the steady amber indicators
above the footer, keeping the timer and unread badge visible. USB `LOAD?`
reports the current flag value. The lights clear when the desktop link expires.
USB `INDICATORS?` reports the connection icon and load flags drawn by the
display driver. When both CPU conditions apply, the total CPU light takes
precedence and only its bit is reported as drawn.

Finished replies move to a small green envelope at the upper right after 15 seconds.
The envelope indicates one or more unread Finished replies. Acknowledge them from
either companion window. USB `REPLIES?` reports the parked reply count.

The companion's **Prism sleep** setting turns the backlight off after the
chosen number of idle minutes even with parked replies. With the idle clock
selected, the envelope appears on the clock face. Heartbeats and read receipts
for parked replies leave the idle timer running. Foreground alerts still wake
the prism. On wake, the backlight uses the active manual or scheduled
brightness. USB `SLEEP?` reports the delay currently sent to the prism,
whether idle sleep is active, and the driven backlight level.

The USB diagnostics `STATE?` and `ALERTS?` report the label drawn on the
prism and its pending count. The paired board reported 2, 1, then 0 as stacked
notices were acknowledged during
a running countdown. A legacy snapshot and the offline timeout both cleared
the count. Readability through the prism at the usual viewing distance still
needs a visual check.

The experimental TCP link uses a key, but does not encrypt traffic. Use it on
a trusted local network; do not forward port 4210 to the internet. If the
device receives a different address, pair again using the new address. A
router reservation or automatic discovery can be added later.

## Idle clock

[Bangers font license](../../assets/clock/Bangers-OFL.txt) accompanies the desktop clock assets.
When clock mode is selected, the paired desktop sends a bounded RGB565 face,
digit tiles, and pet frames in a separate authenticated transfer. The prism
keeps those layers in PSRAM and calculates hands, time, and pet motion locally.
USB `CLOCK?` reports visibility, disconnected status, analog mode, date
position, hop frame, and the locally offset epoch for diagnostics.
`CLOCKWAIT?` reports the configured delay, elapsed idle time, and display gates.
`CLOCKPIXEL? x y` reads one RGB565 pixel from the visible clock canvas over USB.
Both coordinates range from 0 through 239.
