# Running the desktop prototype

From this folder, run:

```powershell
python -m deskbuddy
```

On a Windows PC with Python file associations, double-click `Desk Buddy.pyw` for a launch without a terminal. `run.ps1` is another launcher. The core app requires Python 3.10 or newer with Tkinter. The optional features list their dependencies below. No API keys are required.

## What works now

- Diogenes V2 artwork with a white/cobalt animated default and four static status pot treatments; gentle animation is off by default.
- A pet selector with local import and deletion; the selected pet appears in both windows and persists across restarts. See [pet instructions](PETS.md).
- Optional exported Codex pet PNG artwork via `--pet-sheet`; `--default-buddy` restores the original robot. See [pet integration](PETS.md).
- A 240-by-240 artwork preview for the ESP32-S3-LCD-1.3 prism.
- A real countdown or count-up timer, a time bar, pause, resume and reset.
- Persistent visual alerts. Name calls and timer completion share the top tier
  and appear in arrival order. A new reply can briefly take the foreground
  before returning to a blocking request or the current activity.
- Two independent simulated AI sessions, unread reply counters and interrupt states.
- A movable, always-on-top floating view. Open it with the button or Ctrl+M.
- Keyboard shortcuts while either app window is focused: F1 tests a name alert; F2 shows working; F3 requests approval; F4 shows a ready reply.
- Local timer and motion-setting persistence. Saved state stays next to the application in `.local/state.json`.

Try **Question** for **Coding** and **Approval** for **Writing**. Open
**Alert queue** with **F6** or the button in either companion window. Select
one entry and use **Resolve test input** to resume just that simulated session.
**Acknowledge notice** hides the notice. The waiting test request stays in
the queue until resolved. Live requests are handled in the originating client.

**Reset** clears only the timer and its completion notice. **Clear test signals** clears simulated AI and name activity, leaving a real timer and its notices intact. Repeated name tests coalesce into one notice with a count.

Finished replies get 15 seconds in the foreground from arrival. The newest
reply takes precedence if several arrive close together. After that window an
unread reply appears in the green square at the upper right of the buddy and
prism views. Two or more replies show a count. Clicking the square in either
companion window opens Alert queue with a badged reply selected. Use the
same queue to review replies while another notice is on screen.
**F5** acknowledges the foreground notice.

## Real and simulated inputs

The timer is functional. The manually triggered AI states and name alerts are
labeled tests. Live Codex activity and microphone alerts have their own labels.
The floating window is a regular interactive window.

### Local name alerts

For the Python launcher, install the optional recognition tools from the
project directory.

```powershell
python -m pip install --target .local/name-alert-tools vosk==0.3.45 sounddevice==0.5.6
```

Download `vosk-model-small-en-us-0.15` from the [Vosk model list](https://alphacephei.com/vosk/models).
Extract it into `.local` so the model file is at
`.local/vosk-model-small-en-us-0.15/am/final.mdl`.

Open **View → Name alerts…**, enter a name or short phrase, and select an input.
**Start listening** opens the microphone for the current run. Both companion
views show its status. **Pause** releases the input. The app starts with the
microphone off every time. The name, decoys and tuning are saved locally in
`.local/name-alert.json`. Audio and recognition text stay in memory and are
neither saved to disk nor sent across the network.

A finalized match shows a steady **Someone may be calling you** alert in the
same queue as timer completion. **F1** still tests the alert visuals without
opening a microphone. Use **Match confidence** to tune sensitivity and
**Cooldown** to space repeated matches. Add decoy phrases when an unwanted
phrase contains the same recognized words as the name.

The included setup uses an English speech model. Real-room misses, false
alerts and response time still need testing. This input captures a microphone.
Direct meeting and headphone audio capture is a separate roadmap item.

### Local Codex pilot

In **View → Codex activity…**, choose **One thread**, **One project**, **Windows
profile**, or **Off**. In **One thread**, type a name and press **Down** to open
the filtered list of recent local conversations. The picker uses saved Codex
thread names when available. You can also paste a `codex://threads/…` link
or a thread ID. The watch follows that ID across
project moves and resumes when a local archived thread is restored. **Off**
stops watching. One project matches the selected local folder and its Git
worktrees. Profile mode receives activity from projects running Codex locally
under that user profile.

From the Desk Buddy source checkout, run the hook installer for the selected
scope. Supply `--state-dir` if the companion uses a different data folder.

```powershell
python -m deskbuddy.codex_hook install --project 'C:\path\to\project'
python -m deskbuddy.codex_hook install --profile
```

Keep any machine-specific project hook file out of Git. Review and trust the
registered hooks in Codex, then start a turn with Desk Buddy running. The
companion should show **Codex is working**, followed by **Codex reply ready**
when the turn ends, or **Codex turn interrupted** if it is interrupted. Use
`remove` with the same options to unregister Desk Buddy's hook entries.
[Codex hook discovery and review](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

The hook sends activity types and opaque IDs over an authenticated loopback
connection. Desk Buddy also follows local Codex Desktop lifecycle records in
the selected scope, including installations where Desktop does not run the
registered command hooks. The Desktop reader selects local conversations by
scope before opening their records and consumes new turn events while the
companion runs. It does not replay old replies. This uses the current Desktop
record format and may need an update if Codex changes it.

One-thread watching works with the Desktop reader. Existing Desk Buddy command
hooks can also forward events for the selected thread ID.

Prompts, replies, transcript paths and project paths stay out of forwarded
event messages. Activity is held in memory while Desk Buddy runs.

The local Desktop reader watches new structured Codex questions in the
selected scope. **Input needed** remains queued until the form is answered in
Codex. Each form clears independently. The reader uses local question-tool
and response records and keeps only opaque request IDs and pending status.
The pilot watches questions opened while it is running. Plain-text questions
arrive as part of the normal reply. Firmware with live input support shows
**INPUT NEEDED**.

When Codex marks a watched local Desktop reply read, Desk Buddy removes the
matching finished notice and updates the green badge. For chats with turn
receipts, Desk Buddy matches the published turn ID. For older local chats,
it clears a thread's replies when the Desktop unread flag goes away. If an
opening happened between checks, Desk Buddy briefly waits for an unread flag
to appear in the current local profile before clearing that reply. The Alert
queue can also dismiss notices manually.

Windows hardware verification observed `CODEX WORKING` during a local Desktop
turn and `CODEX READY` with one pending alert after the reply.

Simulated sessions and name alerts do not survive a restart. Timer state does: a running countdown continues to elapse while the application is closed or the PC sleeps. An overdue timer shows its completion notice when the app next opens or resumes. A paused timer remains paused. There is no notification while the app is closed. Closing the main window also closes the floating view; minimizing the main window leaves the floating view available.

Timer anchors use the PC's wall clock, allowing recovery across app restarts and sleep. Changing the system clock affects a running timer. The application does not yet compensate for manual clock changes. The count-up bar fills against the entered duration as a reference; count-up does not stop automatically.

Saved files are validated before loading and replaced atomically when saving. If a file cannot be loaded, the original is kept, a notice appears in the footer, and that run does not overwrite it. Stop the app and move the invalid file aside to create fresh state.

If you pass a custom `--state` path, put it in a private data directory.
Desk Buddy stores the profile settings and imported pets beside that file.

## Experimental approvals from a shared App Server

With Codex watching enabled, Desk Buddy automatically connects when a shared
App Server exposes the default control socket for the same Codex profile. It
starts and stops its own connection and reconnects if the socket becomes
available later. Install the WebSocket dependency once for source launches.

```powershell
python -m pip install --target .local/approval-tools websockets==16.0
```

The connection uses the local Codex CLI on PATH. Open **View → Codex activity…**
to check its status. Desk Buddy reads the status of loaded chats in the active
watch scope. It shows one **Input needed** notice per chat while an approval
is pending. Resolving the approval in Codex clears the notice.

The shared server must own the watched chats. On the tested Windows build,
standard Codex Desktop startup uses a private standard-I/O connection. Running
a separate daemon does not move those chats onto its control socket. The
Desktop history reader still handles structured questions in those chats.
The command-line observer remains available for a custom local socket.

A temporary loopback test with Codex Desktop and Desk Buddy on the same
App Server verified that a native approval raised **Input needed** on the
prism and that resolving it cleared the alert. That launch lacked some of
Desktop's usual tools. Automatic shared startup with the full Desktop toolset
remains unverified on Windows. Keep the standard Desktop launch for everyday
use.

For a temporary local WebSocket test, launch Desk Buddy with
`DESKBUDDY_APP_SERVER_WS_URL` set to the existing server's
`ws://127.0.0.1:PORT` address. Desk Buddy only reads chat status and
reconnects automatically. An unauthenticated loopback listener still exposes
the full App Server API to local programs. Use it only for a bounded test.
The override is scoped to the launch environment.
[Codex App Server transports and authentication](https://learn.chatgpt.com/docs/app-server#protocol)

## Hardware direction

Open **View → Prism sleep…** to enable idle sleep and choose a delay from
1 to 1,440 minutes. It starts off with a five-minute delay ready to use.
The delay starts when the prism is idle and the alert queue is empty. Pending
notices keep the prism awake at its current manual or scheduled brightness.

In **Brightness schedule…**, type a city or region in **Time zone or city** to
filter the list. Press **Down** to open the matches and **Enter** to select one.
Sunrise/sunset fills in the selected city's coordinates from local IANA data
when available. **Minneapolis** uses its own coordinates with
`America/Chicago` time, and **UTC** uses Zulu Point (0°, 0°).
Enable **Use custom coordinates** to enter another location. Coordinates from
older schedules are kept as custom values.

The confirmed target is the **ESP32-S3-LCD-1.3 prism specified by Joe Bentham's desk-buddy repository**. A board has been tested over USB and local Wi-Fi. No board is needed to run the desktop prototype.

The [experimental prism firmware](../firmware/prism_test/README.md) shows Diogenes status artwork, timer snapshots and live Codex activity labels over paired Wi-Fi. The user reports the artwork is readable at desk distance and status colors are harder to distinguish farther away. USB is used for initial Wi-Fi setup and pairing. Tap behavior and viewing-distance legibility still need further testing.

This is tested on Windows. Python/Tk may allow other host platforms later, but macOS/Linux packaging and mixed-DPI monitor movement have not been verified.

## Verification

```powershell
python -m unittest discover -s tests -v
python -m deskbuddy --smoke-test
```

The smoke check renders both windows using temporary state and exits. It does not change your saved timer.

Automated checks cover timer pause/resume, overdue recovery, count-up, persistence, stale/duplicate simulated turn events, two-session independence, alert ordering, acknowledgement isolation, invalid durations and saved-state validation. Windows UI checks covered the main layout at 250% display scaling, a real ten-second countdown, overlapping name/input/timer alerts, acknowledgement from both windows, and F1 from the floating view.

The main window switches to one column at narrow widths. Use **View** (**Alt+V**) to jump to the timer, alerts, buddy and prism controls, or test signals. **F11** maximizes or restores either companion window. The main and floating windows, brightness schedule and USB setup can scroll with the mouse wheel, scrollbar clicks, or **Page Up/Down**. **Tab** and **Shift+Tab** scroll focused controls into view. On Windows, **Alt+Space** opens the system menu for keyboard window movement and sizing.

Screen-reader behavior, mixed-DPI/multi-monitor placement, actual OS sleep/wake, and extended physical-hardware behavior remain unverified. Restart and sleep time jumps were covered in model tests; those do not replace OS or device checks.
