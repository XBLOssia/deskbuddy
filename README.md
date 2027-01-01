# Desk Buddy

A Windows desktop companion with visible timers, persistent alerts and an
expressive pet. The core app uses Python and Tkinter. Optional local integrations
use additional packages. No API keys are required.

This is a desktop prototype with an experimental **ESP32-S3-LCD-1.3 prism** output.
The timer works now. Opt-in features accept local Codex activity and detect a
chosen name or phrase through a microphone. Manually triggered signals are
labeled simulations.

Inspired by [Joe Bentham's desk-buddy](https://github.com/joebentham/desk-buddy),
[MakerSteele's linear-clock-app](https://github.com/MakerSteele/linear-clock-app)
and [MakerSteele's name-alert](https://github.com/MakerSteele/name-alert).
See [credits and upstream licenses](ACKNOWLEDGEMENTS.md).

![Diogenes: default, working, input needed, ready and name-alert pot treatments](assets/pets/diogenes/skins/status-contact-sheet.png)

## Run

Install Python 3.10 or newer with Tkinter. On Windows, the standard Python
installer includes Tk support. From the repository folder:

```powershell
python -m deskbuddy
```

You can also double-click `Desk Buddy.pyw` when Python file associations are
configured, or run `run.ps1`. Tested on Windows with Python 3.13 and Tk 8.6.
On Windows, launching again with the same settings directory reopens the
running window, including when it is hidden in the tray.

## What works

- Countdown and count-up timers, a visible time bar, pause/resume and restart recovery.
- Name calls and timer completion stay on top. The green envelope holds Finished replies after 15 seconds and unanswered questions after 10 minutes. Dismissing a question in Desk Buddy leaves it open in Codex.
- Under **Prisms → Shared defaults → Shared alert rules**, adjust question timing and how long out of usage interrupts the display. By default clocks and graphs resume after 15 seconds while the pet still shows the usage limit.
- Both companion views and the current prism firmware show the pending alert total, including the current notice. The desktop breaks stacked notices down by type. Repeated occurrences grouped under one notice count once.
- Optional prism brightness pulses distinguish a name alert from timer completion.
- **Sources → Name alerts → Configure…** selects a microphone and tunes offline name detection.
  Listening starts only on request. See [name alert setup](docs/PROTOTYPE.md#local-name-alerts).
- **Prism idle display** shows a themed clock or turns the screen off after the idle delay, including when unread Finished replies are parked.
- Two simulated AI sessions, unread reply counts and input/interrupt states.
- **Test calendar alert** previews how a calendar event shares the highest
  alert priority with name calls and timer completion.
- **Sources → Google Calendar → Configure…** connects read-only and syncs timed events from
  the calendars you pick. See [Google Calendar setup](docs/PROTOTYPE.md#google-calendar-sync).
- **Sources → ComfyUI → Configure…** reads local workflow activity and shows a
  separate queued-job count. See [ComfyUI setup](docs/PROTOTYPE.md#comfyui-watcher).
- **Sources → LM Studio → Configure…** monitors availability of a local LM Studio server.
- **Sources → Claude Code → Configure…** watches one local project for
  Working, Reply ready, and Interrupted.
- **Sources → Codex → Configure…** selects one thread, a project, or a Windows profile for the local
  Codex pilot. See [pilot setup](docs/PROTOTYPE.md#local-codex-pilot).
- Codex usage warnings show when the signed-in account is near a limit.
  Diogenes hangs a **Be back later** sign when Codex reports a usage block.
- Built-in connection icons distinguish a Windows internet outage from an
  unavailable Codex connection on both desktop views and compatible prism firmware.
- Amber corner indicators show sustained CPU, single-logical-processor, and GPU load.
- Experimental Codex approval alerts can show **Input needed** on the desktop
  and prism for chats on a shared local App Server. See [setup and limits](docs/PROTOTYPE.md#experimental-approvals-from-a-shared-app-server).
- A movable, always-on-top floating view; open it with **Ctrl+M**.
- **Settings → Hide main window to tray** keeps Desk Buddy running in the Windows
  notification area. See [tray setup](docs/PROTOTYPE.md#windows-tray).
- **Settings → Start at Windows sign-in** is opt-in and launches Desk Buddy in
  the tray after you sign in.
- Keyboard controls: **F1** name test, **F2** working, **F3** approval, **F4** ready reply, **F5** dismiss the current notice from either companion window.
- Press **F6** to review and acknowledge individual alerts or resolve a waiting
  test request. Click the green badge to jump to a parked notice.
- **F11** maximizes or restores the main and floating windows. Use **Ctrl+1/2/3** for Home, Prisms and Sources, **Page Up/Down** to scroll, and **Tab / Shift+Tab** to bring each control into view.
- Diogenes V2, with an animated white/cobalt default and four static status pot designs.
- A local pet changer: select the included pets, import sprite sheets or appearance manifests, and delete imported copies.
- Gentle animation is on by default. Turn it off for a steady display.
- **Prisms → Shared defaults → Quiet hours** keeps priority alerts steady on the prism at
  selected times, with an optional exception for name-alert pulses.
- **Prisms → Shared defaults → Layouts, clock & carousel** previews CPU and GPU history
  graphs, including a split view and two layouts with the selected pet. Choose
  a single default or order a carousel with separate timings for each view.
  **Shared alert rules** controls which notices can interrupt it and how they pulse.
- Local timer/settings persistence in `.local/state.json`.

**Sources → Pets & outages…** assigns pets by activity and controls
[disconnect notifications](docs/PROTOTYPE.md#service-pets-and-outages).
ComfyUI defaults to Silent. Its watcher can stay enabled while the server is closed.

**Home** shows each named prism with its own layout, connection and routed
activity. Click a preview to edit that room. **Prisms → Shared defaults** sets
the starting point for every room. **Sources** manages the integrations.

Tests start on **Desktop only**. In **My prisms → Test signals…**, [choose a test destination](docs/PROTOTYPE.md#testing-one-prism).
Try **10 sec test**, then **Approval**, then **Test name alert**. Acknowledging
an alert reveals the next queued notice. Dismissing an input notice never grants
permission or sends an answer to an AI client.

Choose a pet in the **PET** selector or select **Import…** to add one. See
[pet loading and adaptation](docs/PETS.md) and [Diogenes artwork](assets/pets/diogenes/README.md).
Pet-library synchronization is manual.

## Development status

The experimental prism firmware displays Diogenes or Original robot and a timer
over paired local Wi-Fi. Choose character or enlarged-symbol view in the
companion, and use **Prisms → Add prism…** to name and pair a display
over USB. Paired prisms mirror the same status over Wi-Fi by default. Select a
prism and open **Sources & alerts…** to [route activity and alerts by room](docs/PROTOTYPE.md#routing-sources-and-alerts-by-room)
or **Display settings…** for [room-specific brightness, layouts,
motion and quiet hours](docs/PROTOTYPE.md#display-settings-by-room).
The shared brightness schedule supports fixed times or sunrise and sunset.
Solar scheduling requires optional astronomy and time-zone data.
See [prism setup and limitations](firmware/prism_test/README.md).

The **Prisms → Prism firmware…** dialog installs updates over Wi-Fi after one-time
USB setup. See [wireless firmware updates](docs/PROTOTYPE.md#wireless-prism-firmware-updates).

ChatGPT conversations are a separate roadmap item.
Read the [prototype guide](docs/PROTOTYPE.md)
for behavior and limits, and [research and implementation direction](docs/RESEARCH.md)
for the upstream references and integration questions.

## Verify

```powershell
python -m unittest discover -s tests -v
python -m deskbuddy --smoke-test
```

The smoke check renders both windows with temporary state and exits. Tests cover
timers, persistence, alert ordering, acknowledgement isolation, simulated session
transitions and sprite loading. Screen-reader behavior, mixed-DPI monitor movement,
actual OS sleep/wake and extended physical-hardware behavior still need testing.

## Credits and licenses

This is an independent implementation, with original Python/Tkinter code and no
copied upstream code or Lump artwork. The source code and documentation use the
[MIT license](LICENSE). Bundled Diogenes images have a separate
[artwork license](assets/pets/diogenes/LICENSE-ART.md).

Credit for the projects that inspired the companion, time-management and
accessibility features belongs to Joe Bentham and Steven Steele (MakerSteele).
Their projects and license boundaries are documented in
[ACKNOWLEDGEMENTS.md](ACKNOWLEDGEMENTS.md).
