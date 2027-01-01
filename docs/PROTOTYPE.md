# Running the desktop prototype

From this folder, run:

```powershell
python -m deskbuddy
```

On a Windows PC with Python file associations, double-click `Desk Buddy.pyw` for a launch without a terminal. `run.ps1` is another launcher. The core app requires Python 3.10 or newer with Tkinter. The optional features list their dependencies below. No API keys are required.

## What works now

- **Home** shows named previews, the timer, alerts and source health. The timer expands when started and collapses after reset. **F6** opens the alert queue without scrolling.
- Select a tile under **My prisms** to edit that room. **Prisms → Shared defaults** manages the pet, layout, brightness and alert defaults. **Sources** shows each watcher's scope and status. Choose **Configure…** on its row to change it.
- Each tile draws the desktop's projection of that room's routed activity, including its view, idle delay and carousel position. The connection label reports link status. The preview cannot confirm LCD brightness or the last frame on a disconnected device. Without paired devices, one tile previews shared settings.
- Diogenes V2 artwork with two-pose character loops and three-pose motifs inside fixed symbol tiles.
- A pet selector with local import and deletion; the selected pet appears in both windows and persists across restarts. See [pet instructions](PETS.md).
- Optional exported Codex pet PNG artwork via `--pet-sheet`; `--default-buddy` restores the original robot. See [pet integration](PETS.md).
- A 240-by-240 artwork preview for the ESP32-S3-LCD-1.3 prism.
- A real countdown or count-up timer, a time bar, pause, resume and reset.
- Persistent visual alerts. Name calls, timer completion and the calendar test
  share the top tier and appear in arrival order. A new reply can briefly take
  the foreground before returning to a blocking request or the current activity.
- Two independent simulated AI sessions, unread reply counters and interrupt states.
- A movable, always-on-top floating view. Open it with **Settings → Floating view** or Ctrl+M.
- Keyboard shortcuts while either app window is focused: F1 tests a name alert; F2 shows working; F3 requests approval; F4 shows a ready reply.
- Local timer and motion-setting persistence. Saved state stays next to the application in `.local/state.json`.

### Testing one prism

Open **My prisms → Test signals…** and choose **Send tests to**. Each launch starts
with **Desktop only**. The tiles simulate each room's settings while the
prisms follow live activity. **Next slide** steps through a local copy of
the carousel. **Clear tests** restores the current slide. Fixed layouts stay
fixed. To send tests over Wi-Fi, select a named prism or **All prisms**. The
destination also applies to F1–F4. Changing destinations clears simulated
sessions, alerts, overrides and the test countdown. Renaming a device keeps it
selected. A disconnected prism receives the current state when it reconnects.
Room source filters and alert rules apply to test signals as well. Check
**Prisms → Sources & alerts…** if a selected device stays quiet.

**10 sec test** runs a temporary countdown on the selected destination. It
leaves the Home timer settings intact. Starting a Home timer cancels
the test countdown. An existing Home timer disables the test button.
Use **Clear test signals** to return to live activity without dismissing real
notices. The desktop queue includes tests and live alerts together.

Try **Question** for **Coding** and **Approval** for **Writing**. Open
**Alert queue** with **F6** or the button in either companion window. Select
one entry and use **Resolve test input** to resume just that simulated session.
**Acknowledge notice** hides the notice. The waiting test request stays in
the queue until resolved. Live requests are handled in the originating client.

**Reset** clears only the timer and its completion notice. **Clear test signals**
clears simulated AI, name and calendar activity, leaving a real timer and its
notices intact. Repeated name tests coalesce into one notice with a count.

An updated prism can finish a countdown independently. Wait for **Countdown
armed on prism** before closing Desk Buddy or taking the PC offline. The
powered prism keeps counting and shows **TIMER DONE** at the deadline. On
reconnect, the desktop and prism agree on a single completion. Pause and Reset
take effect on the prism when it receives them, and Desk Buddy shows a pending
clear while it waits. The countdown stays in the prism's memory while it has
power. After a prism restart, Desk Buddy sends the running timer again when
the connection returns.

Finished replies get 15 seconds in the foreground from arrival. The newest
reply takes precedence if several arrive close together. After that window an
unread reply appears as a small green envelope at the upper right of the buddy and
prism views. Questions move to the same envelope after 10 minutes by default.
Each question has its own deadline from arrival. Clicking the envelope opens
Alert queue with a parked notice selected.
**F5** acknowledges the foreground notice.
**Dismiss all** clears pending and badged notices in one click. Dismissing a
question only clears the Desk Buddy notice across rooms. Live approvals
still require a decision in Codex.

## Real and simulated inputs

The timer is functional. Manually triggered AI states, name alerts and calendar
alerts are labeled tests. Live Codex activity and microphone alerts have their
own labels. The floating window is a regular interactive window.

### Calendar alert test

Choose **Test calendar alert** under **Try the signals** to add a simulated
calendar event to both companion views. It shares the highest priority with
name calls and timer completions and stays queued until acknowledged. A
compatible prism shows **CALENDAR TEST**.

### Google Calendar sync

Install the optional tools for the source launcher.

```powershell
python -m pip install --target .local/calendar-tools google-auth-oauthlib==1.5.0
```

In Google Cloud, enable the Calendar API, configure consent, and download the
JSON for a **Desktop app** OAuth client. Keep the downloaded file outside the
repository or in its ignored `.local` folder. For a personal account, use an
external consent screen with your account added as a test user if the app is
in testing. See the [Google Calendar Python quickstart](https://developers.google.com/workspace/calendar/api/quickstart/python).

In Desk Buddy, open **Sources → Google Calendar → Configure…**, choose **Connect…**, and
select that JSON file. Sign in and grant both read-only permissions in your
browser. Pick one or more calendars with **Space** or a click on each row, then
choose **Save calendars**. To keep a notice past the event’s end, choose its
calendar under **Set notice behavior for**, turn off **Auto-dismiss at event
end**, and save. When the same event appears on several watched calendars,
turning auto-dismiss off for any of them keeps the notice until you clear it.
The window lists upcoming timed events and can
refresh the calendar picker or sync immediately.

Desk Buddy queries events from the saved selection once a minute. A timed
event raises one **Calendar event** alert at its start, with a two-minute
window for a delayed sync. All-day events stay out of the alert queue. Shared
copies of the same event at the same time coalesce. The prism receives the
generic label and alert count.

Windows encrypts the connection and selection under your account in the local
settings folder. Event titles stay in the companion's memory. **Disconnect**
removes the saved connection and stops syncing on this PC.

### Local name alerts

For the Python launcher, install the optional recognition tools from the
project directory.

```powershell
python -m pip install --target .local/name-alert-tools vosk==0.3.45 sounddevice==0.5.6
```

Download `vosk-model-small-en-us-0.15` from the [Vosk model list](https://alphacephei.com/vosk/models).
Extract it into `.local` so the model file is at
`.local/vosk-model-small-en-us-0.15/am/final.mdl`.

Open **Sources → Name alerts → Configure…**, enter a name or short phrase, and select an input.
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
alerts and response time still need testing. **Listening · no signal** means
the input has delivered three seconds of digital silence. Some muted devices
send nonzero samples and may still show **Listening**. If audio frames stop
arriving, Desk Buddy closes the stream and reports the interruption. Reconnect
the microphone if needed and choose **Start listening** to reopen the input.
Direct meeting and headphone audio capture is a separate roadmap item.

### Local Codex pilot

In **Sources → Codex → Configure…**, choose **One thread**, **One project**, **Windows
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
companion runs. Once it is reading a Desktop chat's log, Working starts when
the log records a turn starting. A prompt hook cannot replace the turn
already in progress. Chats without a readable Desktop log still use hook
starts. When the reader discovers a long thread log, it seeks back to the start
of the watch so a burst of output cannot hide a completion in the initial
tail. Replies from before the watch stay out of the queue. About every three
seconds, Desk Buddy also checks the recent end of a local log for the exact
turn still marked Working. A confirmed completion or interruption can settle
the display while the normal reader catches up. Project and profile watches
also clear a hook-only Working state once the local database identifies it as
an internal worker. An otherwise unknown turn stays active until there is
evidence about it. This uses the current Desktop record format and may need
an update if Codex changes it.

One-thread watching works with the Desktop reader. Existing Desk Buddy command
hooks can also forward events for the selected thread ID.

Prompts, replies, transcript paths and project paths stay out of forwarded
event messages. Activity is held in memory while Desk Buddy runs.

The local Desktop reader watches new structured Codex questions in the
selected scope. **Input needed** remains queued until the form is answered in
Codex or dismissed locally. Each form clears independently. The reader uses local question-tool
and response records and keeps only opaque request IDs and pending status.
The pilot watches questions opened while it is running. Plain-text questions
arrive as part of the normal reply. Firmware with live input support shows
**INPUT NEEDED**.

When Codex marks a watched local Desktop reply read, Desk Buddy removes the
matching finished notice and updates the green badge. For chats with turn
receipts, Desk Buddy matches the published turn ID. For older local chats,
it clears a chat's replies when its unread flag clears across the local lists.
A reply in a chat that stays open may never be marked unread. Desk Buddy
briefly waits for an unread flag to appear before clearing such a reply. The
Alert queue can also dismiss notices manually.

Windows hardware verification observed `CODEX WORKING` during a local Desktop
turn and `CODEX READY` with one pending alert after the reply.

Simulated sessions and name alerts do not survive a restart. Timer state does: a running countdown continues to elapse while the application is closed or the PC sleeps. An overdue timer shows its completion notice when the app next opens or resumes. A paused timer remains paused. There is no notification while the app is closed. Closing the main window also closes the floating view; minimizing the main window leaves the floating view available.

While Desk Buddy is open, running countdowns and count-ups use the Windows elapsed-time clock. They include time asleep and keep their pace if the system clock changes. Restart recovery uses the PC's clock, so changing it while Desk Buddy is closed can affect the restored reading. The count-up bar fills against the entered duration and keeps counting after the bar fills.
[Windows performance counter documentation](https://learn.microsoft.com/en-us/windows/win32/sysinfo/acquiring-high-resolution-time-stamps)

Saved files are validated before loading and replaced atomically when saving. If a file cannot be loaded, the original is kept, a notice appears in the footer, and that run does not overwrite it. Stop the app and move the invalid file aside to create fresh state.

If you pass a custom `--state` path, put it in a private data directory.
Desk Buddy stores the profile settings and imported pets beside that file.

### Codex usage warnings

With local Codex activity enabled, Desk Buddy checks the signed-in local Codex
profile on PATH at startup and every two minutes. Usage applies to the account
across all watch scopes. The companion warns when any active general Codex
window has 10% or less remaining. It shows **Codex out of usage** when Codex
reports a usage block. The pet keeps its closed pose until a successful check
shows recovery. After 15 seconds the carousel resumes, including fixed clock
and graph layouts. Their footer shows the underlying activity (such as Idle
or Working). Repeated readings of the same block do not restart the timer.
Where Codex reports available credits, Desk Buddy can
show that the included usage has run out while credits are still available.
The app keeps the current result in memory and sends only the usage state to
the paired prism. The read uses its own short-lived connection and works
without the experimental shared approval setup.

Click **Cycle usage test** to step through the warning, closure, recovery,
and live usage. When usage runs out, Diogenes ducks inside the red Idle or
Working pot and hangs a **Be back later** sign. The square symbol view closes
with the matching red artwork. When Codex confirms usage is available again,
the blue recovery sequence takes the sign down and brings Diogenes back out.
During the warning, Idle shows a red Greek-key spiral and Working shows its red
connected bands. Diogenes's pot uses the red versions of its corresponding
motifs. To preview red Working art, select **Working** while the usage test
shows the warning. The desktop and floating views show the remaining usage
alongside other status text, and updated prism firmware shows the red artwork
with a low-usage label. Foreground alerts take priority over the usage states.
**Gentle animation** is on by default. Idle, Working (including running
timers), Input needed, calendar and name alerts, and Finished have two-pose
character loops. In Symbol view, the motif squashes and rebounds in three
poses inside the fixed tile. Red Idle and Working use the same rhythm while
usage is low. Prism firmware runs the loops locally alongside independent
alert pulses. Closure and recovery play once per transition and hold their
final poses. Reduced motion shows the resting or final pose immediately.

**Prisms → Shared defaults → Quiet hours** schedules steady priority alerts on the prism.
Enable the schedule and enter a daily start and end in the PC's local time.
An overnight range such as 22:00–07:00 works across midnight. Alert labels and
the queue remain available. The name-alert exception allows its pulse during
the schedule when **Pulse by default for names and timers** or an explicit
name pulse effect is enabled. A countdown
armed on the prism receives its pulse policy for the expected finish time, so
it can still show a steady completion if the PC disconnects.

In **Prisms → Shared defaults → Layouts, clock & carousel → Layout & idle → After idle delay**, choose
**CPU only**, **GPU only**, **CPU + GPU**, **CPU + pet**, or **GPU + pet**. The
preview uses the same live history as the prism. Desk Buddy keeps two minutes of
samples in memory, with gaps for missing readings. The CPU graph uses total CPU
utilization. The GPU graph uses the busiest GPU engine, as the GPU load
indicator does. The pet layouts use the selected pet's idle animation.

Activity returns the display to its normal view, and foreground alerts take
priority. Parked replies
remain visible in a small envelope above the graph. When a graph is already
showing and the prism loses its connection to Desk Buddy, the plot holds its
last samples and displays **Offline**.

Use **Default display** to show the pet status, clock, clock overlay or any of
the five graphs immediately. The default stays visible through ordinary work,
with the current status and any timer or queue count in the graph footer.
Foreground alerts take over until cleared. **After idle delay** is a separate
choice and can show a different graph, the clock, or a blank screen. Use
**Preview after idle delay** to switch between the two views in settings.

Open the **Carousel** tab to preview a sequence without changing the default.
Use **Add view**, **Remove** and **Move up / down** (or Alt+Up / Alt+Down).
Keep at least two views. Select a row to set its duration from 5 to 300 seconds.
**Apply to all** copies that duration to every view. Use **Next preview** to
step through the sequence. Choose **Use carousel** and **Save** to enable it.
Each room pauses independently when an allowed alert or the after-idle display
takes over and resumes with the remaining time on the same view.
Choose **Keep default display** under **After idle delay** to keep rotating
while idle. The clock overlay follows the Symbol view setting.

### Claude Code activity

Open **Sources → Claude Code → Configure… → Watch project…** and choose the
local project folder. Desk Buddy merges its hooks into that project's
`.claude/settings.local.json`. Keep this file local. Use **Remove hooks and
stop watching** to remove Desk Buddy's entries. Claude Code 2.1.335 or later
provides the Interrupted hook. [Claude Code hooks](https://code.claude.com/docs/en/hooks)

The watch reads activity from the local Claude Code session. The project path
is checked locally and Desk Buddy receives the event and opaque session ID.
Codex keeps the Working label when both assistants are active. A completed
Claude reply uses the existing Finished queue and stays there until dismissed.

### Pairing multiple prisms

With Desk Buddy firmware installed on the new prism, open **Prisms → Add prism…**. Connect the new unit over USB, enter a name and select
its USB port. Use **Set up Wi‑Fi…** if it has yet to join your network. Choose
**Pair prism** to verify the display over Wi-Fi and add it to the list.

The manufacturer's clock demo cannot pair with Desk Buddy. Install the
[prism firmware](../firmware/prism_test/README.md#build-and-upload) over USB
on each new board first. Setup checks for the firmware before it sends Wi-Fi
credentials. If Windows denies access to the port, let any in-progress USB
operation finish and close other serial monitors. If an older copy of Desk
Buddy is stuck on **Working…**, quit it from the tray before retrying.

By default every paired prism receives the same activity, alerts and timer.
Each connection retries independently, so an unavailable prism
can catch up without interrupting the others. If two prisms report the same
finished countdown, the companion creates one completion notice.

Select a device to rename it, open its setup, or update its firmware. If your
router assigns it a new address, **Change address…** verifies the existing
pairing before saving the address. The original single-prism pairing and
wireless-update enrollment are reused automatically.

### Routing sources and alerts by room

Configure a watcher once under **Sources**. Choose **Route to prisms…** or
open **Prisms**, select a room and choose **Sources & alerts…**.

1. In **Live sources**, uncheck anything this room should ignore. Codex includes
   its usage indicators. ComfyUI includes its queue count. CPU / GPU lights
   are independent of graph layouts. Unchecking Timer clears that board's
   countdown when connected. Other rooms and the desktop keep running.
2. In **Alerts & carousel**, leave **Follow shared alert rules** on to inherit
   changes from **Prisms → Shared defaults → Shared alert rules…**. Turn it off to edit
   a separate copy for this room.
3. For **Interrupt carousel**, choose **All**, **None** or **Name + calendar**,
   then adjust individual rows. These choices apply when the room uses the
   carousel. An unchecked reply goes straight to the unread envelope. A fixed
   default layout still follows the notice's effect setting.
4. Choose **Save**. **Mirror everything** followed by **Save** restores all
   sources and shared alert rules without changing the room's display settings.

| Effect | What the room shows |
| --- | --- |
| Default | Normal priority and timing, including the existing priority pulse preference. |
| Keep pulsing | Pulse while the notice is in front. Questions and replies stay eligible until cleared. |
| Pulse twice | Show the notice for about 2.4 seconds, then return to the display or the next notice. Questions and unread replies leave an envelope. |
| Steady | Show the notice for its normal duration without pulsing. |
| Off | Hide this type of notice on this prism, including its envelope. |

**Prisms → Shared defaults → Shared alert rules → Time in front** sets
question time (1–1440 minutes) for the desktop and rooms following shared
rules. It also sets out-of-usage time (1–600 seconds) for those prisms.
Rooms with custom rules use their own times under **Sources & alerts → Alerts & carousel**.
Question timing applies to Default and Steady. Quiet hours still apply to
explicit pulse choices. Each room selects the highest
priority remaining notice. Filtering or timing out a notice leaves the desktop
queue intact. Acknowledging it there clears it across rooms.

Older firmware accepts filtered activity and timed takeovers while connected.
Update each prism for the new brightness patterns and to honor brief or
suppressed timer completions while disconnected. A disconnected prism keeps
the last countdown instructions it received until it reconnects.

### Display settings by room

New prisms follow **Prisms → Shared defaults**. In **Prisms**, select a device and open
**Display settings…**. Check the room name in the title and preview Working,
the idle view or Input needed. The preview stays on the desktop until you save.

- Choose Character or Symbol, a default layout, an idle layout and a delay.
  A fixed default layout takes that prism out of the shared carousel. For a
  clock over the status icon, choose Symbol. The pet and clock design stay shared.
- Set a fixed brightness from 0 to 100% to replace the shared schedule for
  this prism. **0% keeps the backlight off even during alerts.** A later USB
  brightness change takes priority until the target changes. Clear the checkbox
  to resume the shared schedule or the prism's manual level if scheduling is off.
- Set gentle animation, alert pulses or quiet hours separately. Quiet hours
  use the computer's local time and can allow name pulses.
  [Test signals](#testing-one-prism) can send
  a test to just one room.

Choose **Shared** for one option or clear its override checkbox to follow
future changes. **Use shared settings** resets the whole form. Choose **Save**
to apply it or **Cancel** to leave the prism unchanged. Saved options follow
the device when renamed and apply when it reconnects.

### Service pets and outages

Open **Sources → Pets & outages…** and choose **Save**. Codex, Claude Code,
ComfyUI, Google Calendar, name alerts and the timer can each use the shared
pet, Diogenes or Original robot. Each prism picks its pet after applying
room filters and alert priority. When a reply moves to the envelope, the
current activity or idle pet returns. Symbol artwork and the little pet on
clocks and graphs follow the same choice. LM Studio reports availability only.

| If unavailable | Behavior | Default for |
| --- | --- | --- |
| Silent | Keep monitoring and show health only in Sources. | ComfyUI |
| Corner badge | Keep the current screen and add a small amber label. | LM Studio |
| Brief notice | Allow a full notice for the first five seconds of an outage, then keep the badge until recovery. | Internet, Codex |
| Stay visible | Keep the full notice while idle until the service returns. | Optional |

Active work, running timers and foreground alerts take precedence. A room
that blocks connection interruptions in its carousel gets at most a badge.
A muted source sends neither. Badges use NET for internet, CX for Codex,
CUI for ComfyUI and LM for LM Studio. A plus sign means other services are
also down. Badges alone do not wake a blank display or pause a carousel.

Update each prism to V13 firmware for the badges and temporary character
and symbol changes. Older firmware keeps its shared status artwork. Silent
mode and the time limit on full notices work with earlier firmware.

### Connection indicators

**No internet connection** shows a crossed-out Wi-Fi symbol when Windows reports
that it has lost internet access, including when the local network is still up.
Desk Buddy reads Windows' connectivity state without running an additional
internet probe. **Codex unavailable** uses a crossed-out chat bubble when the
active Codex watcher's account-status request fails. A successful request clears
that state, even if no usage figures are available. This check measures the
account connection and can lag a momentary interruption in an individual turn.

ComfyUI uses a crossed-out group of nodes and LM Studio uses stacked layers.
The built-in icons work with every pet in both display modes. Loss of the
prism's own link to the desktop remains a separate firmware indication.
Use **Cycle connection test** to step through the internet and Codex icons, then
return to live status. **Clear test signals** also ends the simulation.

### ComfyUI watcher

Open **Sources → ComfyUI → Configure…**, check **Watch ComfyUI on this PC**
and enter the port shown by your local instance. The suggested port is 8000.
Standalone installations often use 8188. Uncheck the watcher or enter 0 to
disable it. The Sources row will show **Off**. The setting persists.

Desk Buddy reads the loopback queue every three seconds and keeps only the
running and pending counts. With compatible firmware, the prism displays
**COMFYUI WORKING** or **COMFYUI QUEUED**. With **Silent** selected, closing
ComfyUI clears its activity and reopening it resumes monitoring automatically. The upper-left
**Q** badge counts queued jobs separately from alerts and clears when the
queue empties or the server goes offline. Foreground alerts keep their
priority, and live Codex work and running timers take priority over ComfyUI.
[ComfyUI server routes](https://docs.comfy.org/development/comfyui-server/comms_routes)

### LM Studio availability

In **Sources → LM Studio → Configure…**, check **Watch LM Studio on this PC** and enter the local server port
(usually 1234). The watcher starts off. The selected port persists across
restarts, and entering 0 disables it.

Desk Buddy checks the local model list every five seconds and discards the
response after checking its format. An empty list counts as Online.
**Access restricted** means the endpoint requires authorization. Desk Buddy
sends no credentials. If the endpoint goes offline, Sources shows its status
and the default indicator is an **LM** badge. Codex work, timers,
ComfyUI jobs, and foreground alerts keep their display priority.
This check measures server availability. Bionic run activity is a future integration.

### CPU and GPU load indicators

The Windows host samples system performance counters every two seconds. A steady
amber **CPU** light appears in the lower left after total CPU use reaches 90%
for at least 10 seconds. If the same logical processor instead stays at or
above 95% for at least 10 seconds, the light reads **CPU 1**. It refers to one
logical processor, regardless of its number. The **GPU** light in the lower
right uses the busiest GPU engine across adapters, with the same 90% threshold.
The counters aggregate processes on each engine. Counters unavailable on the
host leave the corresponding light off.

The lights clear after at least five seconds at or below 80% for total CPU and
GPU, or 85% for one logical processor. They sit alongside the timer, unread
badge, character, and other states. A lit indicator keeps a compatible prism
awake if idle auto-sleep is enabled. Only indicator flags are sent to the paired
prism. Use **Cycle load test** under Test signals to preview each light and
both together without running a workload.

## Windows tray

Choose **Settings → Hide main window to tray** to keep the timer, prism connection
and any active listening sessions running in the background. An open floating
view stays available. Select the Desk Buddy icon in the Windows notification
area or choose **Open Desk Buddy** from its menu to restore the main window.
Choose **Quit Desk Buddy** to save state and exit.

Enable **Settings → Start at Windows sign-in** to launch Desk Buddy in the tray
when you sign in. The option starts off and applies to your Windows account.
Uncheck it in the same menu to remove the sign-in entry. Use the tray icon to
open the companion after sign-in. If Windows cannot show the tray icon,
Desk Buddy opens its main window instead. If you move the checkout or portable
executable, turn the option off and back on from the new location.

The Windows executable includes tray support. For the Python launcher, install
the optional [pystray package](https://pystray.readthedocs.io/en/latest/usage.html)
into the project's ignored tools directory.

```powershell
python -m pip install --target .local/tray-tools pystray==0.19.5
```

## Experimental approvals from a shared App Server

With Codex watching enabled, Desk Buddy automatically connects when a shared
App Server exposes the default control socket for the same Codex profile. It
starts and stops its own connection and reconnects if the socket becomes
available later. Install the WebSocket dependency once for source launches.

```powershell
python -m pip install --target .local/approval-tools websockets==16.0
```

The connection uses the local Codex CLI on PATH. Open **Sources → Codex → Configure…**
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

## Wireless prism firmware updates

Install the update-capable prism firmware over USB once. With the prism paired
and its data cable connected, open **Prisms → Prism firmware…**, enter the USB
port, and click **Enable over USB**. The app saves a separate per-prism update
key beside its local settings.

For later updates, open the same window, choose the Desk Buddy application
image `prism_test.ino.bin`, and confirm. Desk Buddy verifies the file and the
prism, sends it over Wi-Fi, and checks that the prism comes back on the new
firmware. The prism keeps its Wi-Fi and display settings across the restart.
See the [firmware build instructions](../firmware/prism_test/README.md#build-and-upload).

## Hardware direction

Open **Prisms → Shared defaults → Layouts, clock & carousel…** to pick a clock placement.
**After idle delay** keeps the existing idle clock behavior. **Clock as main view**
shows the selected digital or analog face during ordinary activity. **Clock over
status icon** follows the clock type in **Symbol** view. Digital time appears in the
upper left with an optional transparent background. Analog hands and dial markings
sit over the center of the icon at about 42% icon brightness. The footer and badges
retain their usual colors. Select **Original robot** or **Diogenes** in Prisms → Shared defaults
to switch the prism's character and symbol pack. Both placements yield to foreground
alerts and return when the alert clears. The digital overlay moves below a ComfyUI
queue count when needed. Try Working, Idle and Input needed in the settings preview.

For the idle timeout, choose **Show clock** or **Screen off**
after 1 to 1,440 idle minutes. The default delay is five minutes. Parked Finished
replies stay in the queue while the prism follows its idle setting. The idle clock
shows the green envelope. Reading a parked reply leaves the idle delay running.
A new foreground alert wakes the prism at its configured brightness. The brightness schedule
also applies to the clock.

The live settings preview shows the selected pet, with a slow hop even when
the prism uses Symbol view for its states. **Gentle animation** controls that
motion. Digital clocks use 24-hour time with optional seconds to the right.
The default Diogenes typeface is Bangers. Analog faces offer Cathedral,
Mercedes, and Sword hands, optional seconds, four dial markings, and a date
capsule at 3, 4:30, or 6. If the PC disconnects during an idle clock, the prism
keeps time at the last synced UTC offset and shows **Offline** above the clock.
Desk Buddy resends the clock layers and time after a prism restart.
Source users can add the preview tools with
`python -m pip install --target .local/image-tools Pillow`.

In **Brightness schedule…**, type a city or region in **Time zone or city** to
filter the list. Press **Down** to open the matches and **Enter** to select one.
Sunrise/sunset fills in the selected city's coordinates from local IANA data
when available. **Minneapolis** uses its own coordinates with
`America/Chicago` time, and **UTC** uses Zulu Point (0°, 0°).
Enable **Use custom coordinates** to enter another location. Coordinates from
older schedules are kept as custom values.

The confirmed target is the **ESP32-S3-LCD-1.3 prism specified by Joe Bentham's desk-buddy repository**. A board has been tested over USB and local Wi-Fi. No board is needed to run the desktop prototype.

The [experimental prism firmware](../firmware/prism_test/README.md) shows Diogenes or Original robot, timer snapshots and live Codex activity labels over paired Wi-Fi. The user reports the artwork is readable at desk distance and status colors are harder to distinguish farther away. USB is used for initial Wi-Fi setup and pairing. Tap behavior and viewing-distance legibility still need further testing.

This is tested on Windows. Python/Tk may allow other host platforms later, but macOS/Linux packaging and mixed-DPI monitor movement have not been verified.

## Verification

```powershell
python -m unittest discover -s tests -v
python -m deskbuddy --smoke-test
```

The smoke check renders both windows using temporary state and exits. It does not change your saved timer.

Automated checks cover timer pause/resume, overdue recovery, count-up, persistence, stale/duplicate simulated turn events, two-session independence, alert ordering, acknowledgement isolation, invalid durations and saved-state validation. Windows UI checks covered the main layout at 250% display scaling, a real ten-second countdown, overlapping name/input/timer alerts, acknowledgement from both windows, and F1 from the floating view.

The main window switches to one column at narrow widths. Press **Ctrl+1**, **Ctrl+2** or **Ctrl+3** to open Home, Prisms or Sources. **Alt+V** opens Settings. **F11** maximizes or restores either companion window. The main and floating windows, brightness schedule and USB setup can scroll with the mouse wheel, scrollbar clicks, or **Page Up/Down**. **Tab** and **Shift+Tab** scroll focused controls into view. On Windows, **Alt+Space** opens the system menu for keyboard window movement and sizing.

A live Windows check produced one timer alert after sleeping past the deadline.
The same round verified prism power-cycle reconnect with the latest state,
tray launch at Windows sign-in, and the prism's **CALENDAR TEST** label and
acknowledgment. In a separate live test, the powered prism finished a
32-second countdown after Desk Buddy had closed and the heartbeat had expired.
Reopening Desk Buddy showed one **Time is up** alert, and the count stayed at
one on both displays after another heartbeat. The low-usage test drew red
Idle and Working artwork in both prism views. After a Wi-Fi firmware update,
the prism's display-driver diagnostics confirmed all 17 frames of each red
Idle and Working closure, the held sign, and all 17 frames of the blue recovery
in reverse in both views.

After another Wi-Fi update, the prism's display driver drew and cleared both
simulated connection icons and every load-light combination in Character and
Symbol views. An 18-second workload pinned to one logical processor lit
**CPU 1** after 14.2 seconds and cleared 8.1 seconds after the workload ended.
Closing the test companion produced **OFFLINE** after the heartbeat expired,
with both load lights off.

Screen-reader behavior,
mixed-DPI/multi-monitor placement, and extended physical-hardware use remain
open.
