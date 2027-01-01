# Desk Buddy for ChatGPT: desktop prototype

The native Windows prototype runs locally with a timer, simulated AI and name signals, persistent visual alerts and an always-on-top floating view. The local Codex hook pilot and paired prism have independent setup.

Run `python -m deskbuddy` from this folder, or double-click `Desk Buddy.pyw` on Windows with Python file associations. See [prototype instructions and verification](PROTOTYPE.md) for controls, restart behavior and known limits. No third-party packages are needed.

Diogenes V2 is now the default project artwork, with separate pot colors and patterns for the desktop statuses. See [pet integration](PETS.md) and the [published artwork notes](../assets/pets/diogenes/README.md). Use `--default-buddy` for the original robot or `--pet-sheet` for another pet PNG. Pet-library synchronization remains manual.

The proposed product combines an expressive desk companion, visible time remaining, and visual alerts when someone may be calling your name. A small Windows companion should coordinate them, with a desktop display for development and a physical display as an additional output.

The user confirmed a desktop prototype first, followed by the **ESP32-S3-LCD-1.3 prism specified in desk-buddy's repository**, with its connected PC running the companion. A physical board now displays status artwork and a timer over Wi-Fi; the user reports good desk-distance readability and less-distinct status colors farther away. See the [hardware proof](../firmware/prism_test/README.md). Windows is the current host implementation. The exact ChatGPT surface remains an open integration choice.

## What the three projects contribute

| Reference | Verified contribution | Adaptation needed |
| --- | --- | --- |
| [Joe Bentham's desk-buddy](https://github.com/joebentham/desk-buddy/tree/f8c5750c0ecd14d636c368f632f75a2f02d2f28e) | ESP32-S3 prism display, animated activity states, several-session counters, tap input, USB/Wi-Fi transport. The supplied host bridge targets macOS and Claude. | A Windows bridge and OpenAI event adapters. Existing firmware can show moods and counters; countdown bars and name-alert text need firmware/art changes. |
| [MakerSteele's linear-clock-app](https://github.com/MakerSteele/linear-clock-app/tree/8e3ad985098123bc9b6ebc85b915cbe831fd2fc8) | Draining timer bars, count-up/countdown tasks, projects, due dates, pop-out timer strips, milestone chimes, checklists and calendar features. | Its public implementation is an Android/Capacitor app. Native overlays, alarms and calendar integration need Windows equivalents. Its Raspberry Pi/LED-tower clock code is explicitly not public yet. |
| [MakerSteele's name-alert](https://github.com/MakerSteele/name-alert/tree/1a2659ad0c9da0696b3e68473f5a0f80d79e6a70) | Windows tray app, offline Vosk recognition, selectable microphone, names and decoy words, confidence threshold, cooldown, click-through visual alerts and optional sound. | Emit an event to the companion as another alert output; retain local recognition and tuning. Add a persistent, steady alert option. |

These are complementary references. The Android clock app is useful design and source material, but it is not a ready-made Windows or ESP32 clock service.

## ChatGPT and Codex integration

The first integration should observe activity from an existing AI client. It does not need to make additional model requests merely to animate a status indicator.

| Surface | Evidence and proposed route | What remains unverified |
| --- | --- | --- |
| Codex | Official [hooks documentation](https://learn.chatgpt.com/docs/hooks) describes prompt submission, permission requests, tool events, stop, interrupt and session lifecycle events. A local adapter can translate these into companion events. The installed CLI reports version 0.152.1 and exposes hook-trust controls. | Actual event delivery from this installed desktop app, trust/setup flow, ordering and restart behavior. |
| ChatGPT Work | OpenAI's [plugin architecture](https://developers.openai.com/plugins/concepts/plugins) explicitly includes lifecycle hooks in the Codex runtime used by ChatGPT Work and Codex. A plugin can package the adapter. | Which execution host runs it and how events reach the Windows companion. Installing a web plugin does not deploy local command scripts. |
| Other ChatGPT web, desktop or mobile chats | Treat as a separate integration investigation. | This review did not establish a general activity feed for every ChatGPT conversation. Do not advertise universal monitoring. |
| A client built around Codex App Server | The official [App Server guide](https://learn.chatgpt.com/docs/app-server) documents structured thread status notifications, including waiting for approval, and turn events. | Passive access to sessions owned by an existing app must be proven. Starting another server does not establish access to the app's live sessions. |

Initial labels should be **working**, **approval requested**, **reply ready**, **interrupted**, and **connection unknown**. A permission hook alone does not prove that a human prompt remains pending. A stopped turn does not prove that the user's whole task is complete, and a ready reply stays unacknowledged until there is a real acknowledgement signal.

Questions awaiting an answer need a verified input-request/status signal. Do not infer them by searching the assistant's prose for question marks. Do not infer subscription usage limits from elapsed time or token counts.

The local Codex pilot consumes command hooks and watches local Codex Desktop
turn lifecycle records for a selected project or the Windows profile. It passes
event type and opaque session and turn identifiers to the companion. The
selected project is matched by its local folder and Git worktrees. Verify how
repeated and continued turns affect the display in a trusted desktop session.
[Codex hook events and scopes](https://learn.chatgpt.com/docs/hooks)

## Proposed Windows architecture

```text
Codex / supported ChatGPT Work events ----+
Local microphone -> name recognizer -----+--> local companion service
Tasks / timer deadlines -----------------+         |
Optional calendar reader ----------------+         +--> desktop buddy + timer strip
                                                  +--> visual alert overlay
                                                  +--> optional ESP32 display
```

Keep the character, timer and alerts as independent state. An incoming name alert can temporarily take visual priority while the timer keeps running and AI requests remain queued. Closing an overlay must not clear an unrelated AI request.

Use a local event boundary with event ID, source, session/turn ID where applicable, event type and timestamp. Deduplicate deliveries and reject stale transitions for a previous turn. Send state snapshots on display reconnect. A missing heartbeat should show an unknown connection state rather than successful completion.

The original [firmware protocol](https://github.com/joebentham/desk-buddy/blob/f8c5750c0ecd14d636c368f632f75a2f02d2f28e/firmware/src/main.cpp) already supports mood, color, counters and heartbeat commands. A first physical proof could use those without changing the art. A true time bar, readable name banner or different character is additional display work.

## Features to build first

1. **An expressive buddy with explicit labels.** Show AI activity and several-session counts. Color supports text and shape; it is never the only signal. A tap or hotkey can acknowledge a reply, with no automatic approval of AI actions.
2. **One useful timer.** A draining bar, task label, remaining minutes, pause/resume and a count-up option. Support staying visible along a screen edge. Completion persists until acknowledged. Handle sleep/wake from stored deadlines instead of assuming a UI tick always runs on time.
3. **Name alerts as a core feature.** Local recognition with a clear listening/paused/error indicator, a selected microphone, test control, and adjustable confidence/cooldown. Start with a steady labeled alert; make motion and sound optional. Tune names and decoys with examples from the actual room.
4. **A small alert queue.** Name alerts, timer completions and the calendar test share the highest-priority tier, in arrival order. A new reply can briefly cover a blocking input notice, then move to the unread badge.

The name-alert source checks finalized recognition results through `AcceptWaveform` / `Result`; its audio block duration is not its complete detection latency. Measure misses, false alerts and response delay before treating room performance as established. Use plain tuning labels such as “Catch more” and “Fewer false alarms.”

Listening to people in the room and detecting a name inside meeting/headphone audio are different inputs. The reviewed Windows implementation captures a microphone; system-audio/meeting capture is a separate feature to verify.

## Keep the first version bounded

- Local recognition, with no raw audio or transcripts retained by default. Discard prompts and assistant messages from hook payloads before forwarding status events.
- Microphone off until explicitly enabled, and fully released when paused. Show microphone failures rather than continuing to display “listening.”
- Local IPC or a loopback-only authenticated service for the PC. Hardware receives only the minimum display state, not AI credentials or audio.
- Quiet hours and reduced-motion/steady-alert settings apply across the companion. Allow a separate choice for name alerts during focus time.
- Start calendar work as an optional read-only feature. Voice task capture, calendar editing, phone sync, Slack and elaborate tap animations can follow the first useful build.
- Use the desktop view to develop behavior for the confirmed prism. Its 240-by-240 character screen can be paired with a PC timer strip and readable alert text rather than crowded with every feature. The current proof uses USB setup and local Wi-Fi for status.

## Implementation sequence and evidence

| Stage | Concrete result | Required verification |
| --- | --- | --- |
| Desktop interaction proof | Buddy, time bar and persistent alert queue driven by labeled synthetic events. | Simultaneous events, acknowledgement, keyboard access, multi-monitor layout and reduced motion. Clearly identify simulated inputs. |
| Real AI adapter | One supported client delivers activity to the companion. | Working, approval flow, ready reply, interruption, concurrent sessions, disconnect and reconnect. Confirm what the chosen client actually emits. |
| Single-thread watching | The local Desktop pilot can watch one selected thread ID alongside the project and profile scopes. | Fixtures cover switching and disabling watches, isolation from other threads, archive and resume, and project moves. A paired device test with concurrent live turns remains open. |
| Live structured questions | The local Desktop pilot shows **Input needed** for a new structured question and clears the matching form when answered. | A live project-watch test confirmed **INPUT NEEDED** with one pending alert on a paired prism, followed by **CODEX WORKING** with zero pending alerts after the answer. Remote hosts and restoring requests already open on startup remain separate work. |
| Experimental live approvals | Desk Buddy connects to the same profile's shared local App Server when available. | An isolated App Server verified Windows control-socket discovery, status polling and reconnection. A temporary loopback test verified a native Desktop approval and its resolution on the prism through Desk Buddy's direct observer. That launch lacked some Desktop tools. |
| Automatic Windows shared App Server startup | Have standard Codex Desktop startup own a shared local endpoint while preserving its usual tools. | The tested Windows build skips Desktop's local-daemon startup path. Verify automatic startup, normal Desktop tooling, and an approval that appears and clears on the prism through the direct observer. |
| Real name detection | Opt-in offline microphone recognition uses the existing alert queue. Settings persist and listening starts off. The app shows digital silence and closes a stalled microphone stream. | Synthetic speech matched the selected name and rejected a decoy and unrelated target. Simulated capture covered silence, audio returning, and stalled-stream cleanup. Live verification is parked until a microphone is available. Then check recognition, response time, mute, reconnect and sleep/wake. |
| Timer reliability | Running countdowns and count-ups use elapsed time, including Windows sleep. The saved wall-clock checkpoint carries them across desktop restarts. An armed countdown can also finish on the powered prism. | A live Windows sleep/wake check produced one timer alert. Automated checks cover clock changes, pause/resume, overdue recovery, and prism completion handoff. Clock changes during a desktop shutdown can affect recovery on the PC. |
| Calendar alert prototype | A simulated calendar event uses the highest-priority alert queue on the desktop, floating view and compatible prism firmware. | The prism displayed the test label and cleared it on acknowledgment in a live check. Automated checks cover overlapping alerts and the count on older firmware. |
| Optional calendar integration | Read-only Google Calendar pilot with a multiple-calendar picker and foreground alerts for timed events. Apple and Outlook are later options. | Verify consent and reconnect with a real Google account. Fixture checks cover multiple calendars, calendar removal, cancellation filtering, time offsets, and duplicate alerts. |
| Physical output | The prism keeps an armed countdown when heartbeats stop and otherwise shows an offline state. The desktop waits five seconds between failed attempts and sends the latest snapshot after reconnecting. | A live power-cycle check confirmed that the prism showed the latest desktop state on reconnect. Automated checks cover incomplete acknowledgments, retry pacing and state replay. Viewing-distance legibility and tap behavior still need checking. |
| Distance-friendly appearance | Offer a selectable symbol-only view using the pot's recognizable status motifs and colors, alongside the character view, and connect the preview and physical-device choice. | Check each state at the user's usual viewing distances, retain legible text or shape cues, and verify selection, restart, and reconnect. |
| Clock as the main prism view (local prototype) | Let the user choose the existing clock face as the normal display. Show it immediately, including during ordinary activity, without waiting for the idle delay. | Check startup and the Idle-to-Working transition. Verify that priority alerts can take the foreground and that the clock returns after dismissal. |
| Clock overlay for Symbol view (local prototype) | Offer digital time over the current status symbol with a dark or transparent background. Preview the time and symbol together in Prisms → Shared defaults. | Compare placements on the 240 × 240 prism at desk distance and across the room. Check that the motif, unread badge, and timer remain legible together. |
| Idle load graphs | Two minutes of total CPU or overall GPU usage, both graphs in a split view, or either graph above the selected pet. Prisms → Shared defaults previews the current history. | Sample data verified all five layouts on the paired prism after the idle delay, including the pet hop. Working and Input needed replaced the idle display. Live Windows CPU and GPU sampling was checked separately. |
| Default prism display | Choose the clock, status, symbol overlay, or any graph as the immediate display. The after-idle choice remains independent. | On the paired prism, all five default graphs appeared immediately. The graph stayed up during Working and a countdown, yielded to a question and timer completion, and returned afterward. A separate split graph took over after one minute. The main analog clock also appeared during Working. |
| Rotating display carousel | Choose at least two default views and a rotation interval. Keep rotating after idle or use the separate after-idle display. | On the paired prism, pet status, analog clock, CPU, and GPU + pet rotated in order. A question held the CPU view for two intervals, then CPU resumed. Keep default display continued past the one-minute idle delay. |
| Integrated setup and Windows app | Bring prism configuration and the companion preview together, and provide a Windows executable with persistent user settings. | Check installation/launch, existing settings migration, USB and Wi-Fi setup, assets, dependencies, and behavior when launched without a console. |
| Network setup and diagnostics | After the basic Wi-Fi link, offer DHCP or a user-specified static IP with subnet, gateway and DNS, and a way to view/copy the device's Wi-Fi MAC address. | Verify static settings, reconnect and fallback/recovery from invalid settings, duplicate-address handling and changing networks. Avoid publishing actual network identifiers. |
| Optional attention patterns | Shared and per-room notice rules offer default, repeating, two pulses, steady and off. Quiet hours include an optional name exception. | Two-board USB brightness samples confirmed two dips for a question, repeating approval pulses, steady and hidden alerts, four dips for two successive calendar events, and the quiet-hours exception. Visual comfort at viewing distance still needs human review. |
| Stacked alert counts | The desktop, floating view, and current prism firmware show the total awaiting acknowledgement, including the current notice. The desktop shows a by-type breakdown when notices stack. | Keep repeated occurrences grouped under their notice. Verify priority changes, acknowledgement, and count accuracy after restart. Check that the prism count is readable at a distance alongside the current state. |
| Reply priority and unread badge | Briefly foreground new replies below name calls and timer completion. Return to a blocking input notice or current activity after 15 seconds, with older unread replies in the green badge. | Verify overlaps, staggered expirations, individual acknowledgement, and prism readability. |
| Time-aware brightness | After basic physical output works, add user-selected day and night brightness from 0–100%, with either fixed local times or sunrise/sunset and an IANA time zone such as America/Chicago. Sunrise/sunset also needs a user-selected location; a time zone alone does not locate the sun. | Verify daylight-saving changes, restart and reconnect, schedule transitions, missing time or location, polar day/night, and manual overrides. Confirm 0% turns the backlight fully off and that the user can still restore brightness. |
| Searchable schedule time zones | The prototype filters the existing IANA list by city or region in both modes. Sunrise/sunset uses the selected city's coordinates by default, with custom coordinates available. | The Windows preview checks cover city and region searches, keyboard selection, automatic coordinates, and reopening a saved schedule. |

The experimental fixed-time and sunrise/sunset schedules run from the desktop companion. The
prism retains its last level offline and resynchronizes when the companion
reconnects. A USB manual change overrides the current period through restarts;
the next scheduled transition or an explicit schedule edit resumes scheduling.
Windows installations need IANA time-zone data for names such as
America/Chicago. Sunrise/sunset uses default or custom coordinates and Astral;
the user reports that solar setup appears to work, with an actual after-sundown
transition still pending. Extended sleep/wake testing also remains to be done.

## Additional status integrations

Desk Buddy accepts a reachability report from each enabled service. A report is
reachable, unavailable, or unknown. Service adapters can reuse the built-in
connection artwork, offline labels and alert priority. The prism receives a
fixed status label and keeps the current timer and alert counts.

- **Claude Code on Windows.** The opt-in project watch reports prompt submission,
  completed replies, and interruptions through the existing activity and alert
  model. Claude sessions have their own identifiers. A paired prism showed
  all three states from sample hook events. Claude Code 2.1.341 also emitted all
  three hooks against a local model fixture. In a parallel test, a reply from
  that fixture took the prism foreground during an actual Codex turn, and
  Claude Interrupted appeared after Codex finished. Authenticated terminal
  and local Desktop Code tests are pending an account with Claude Code access.
  Claude Free includes chat. Claude Code requires a paid Claude plan or
  Console API access. [Claude Code user FAQ](https://support.claude.com/en/articles/14554922-claude-code-user-faq)
  Add pending approvals and questions after
  verifying that each can be cleared reliably. Ordinary Claude chat and
  cloud sessions need separate integration evidence.
  [Claude Code hooks](https://code.claude.com/docs/en/hooks)
  [Local Claude Code settings](https://code.claude.com/docs/en/settings)
- **ComfyUI queue watcher (live-tested).** With three real image jobs, the
  paired prism showed ComfyUI Working with two jobs waiting, then one. The
  badge cleared while the last job was still running, and the prism returned
  to Idle after it finished. A second three-job run with Codex working in
  the regular profile verified the same badge countdown with Codex in front.
  Offline and recovery have separate sample-response coverage. Per-job
  Finished and error alerts still need a way to select which jobs to watch.
  [ComfyUI server routes](https://docs.comfy.org/development/comfyui-server/comms_routes)
- **LM Studio Bionic.** The optional local-server watcher checks the
  OpenAI-compatible `GET /v1/models` and discards model names.
  A live check showed Online in Sources while the buddy stayed Idle.
  Desktop checks cover an unavailable server, recovery, and ongoing ComfyUI
  work retaining priority. Working and Finished remain open until a supported
  Bionic activity feed can report runs from the desktop application.
  [LM Studio models endpoint](https://lmstudio.ai/docs/developer/openai-compat/models)

Confirm the configured local endpoints and verify reachability and recovery
using read-only requests.

## Multiple prisms

1. **Mirror to named devices on the home network.** The companion uses a local
   device list and reuses the original pairing. Each prism has its own
   connection, reconnect status, pairing, and firmware update credentials.
   The devices share display state and the companion reconciles timer
   completion once per run. Setup and firmware updates target the selected
   device. Two physical prisms showed the same live Codex Working state.
   A separate desktop test verified matching input, name and calendar alerts,
   priority and dismissal with three pending notices, and a Finished reply
   settling into the unread envelope. Both boards finished a shared countdown
   with desktop sends paused beyond the heartbeat timeout. The companion
   received both completions and created one timer notice. USB readback
   confirmed both returned to Idle with the queue and countdown cleared.
   In a physical power-cycle test the second prism continued receiving
   input and calendar alerts while the first was unplugged. The first
   reconnected 3.1 seconds after Windows detected its USB return and
   displayed the current two pending alerts without a new desktop event.
   Both then followed the same acknowledgments and returned to Idle.
2. **Room-specific display choices.** The desktop stores overrides by paired
   device. A room can follow shared settings or select its own view, default
   layout, idle layout and delay, motion, fixed brightness, priority pulses
   and quiet hours. The named preview shows sample layouts before saving.
   Clock styling, the pet and the carousel sequence remain shared.
   A two-board test confirmed different layouts and brightness during Working.
   One board slept after a minute while the other stayed lit. A shared name
   alert woke the sleeping board and pulsed only the other. Both returned to
   their previous settings, including the second board's USB brightness override.
   One earlier run missed the sleep deadline. Check the board's idle timer
   and connection history if this recurs.
3. **Targeted Diagnostics.** The session's destination can be all prisms,
   one named prism or desktop only. A two-board test verified independent
   Working, Input, name, connection and CPU signals and a ten-second countdown
   with completion on just one board. An injected Codex activity event reached
   the other board during the Input test. Both received a broadcast calendar
   test and returned to Idle after clearing.
4. **Source and alert routing.** New rooms mirror all sources and shared
   alert rules. A two-prism Wi-Fi test with injected events and USB readback
   verified separate Codex and Claude activity, Input needed and Claude ready,
   a ComfyUI queue of three on one board and a CPU light on the other. One
   room continued rotating while the other showed calendar and name alerts.
   A brief calendar notice returned to Idle while still pending on the desktop.
   Only the selected board armed and completed a ten-second test countdown.
   Updated firmware on both boards also passed All, None, Name + calendar and
   approvals-only interruption checks. With desktop sends paused, both timers
   finished. The room permitting a brief interruption pulsed twice and the
   other stayed steady. Tests before, during and after the link timeout
   confirmed that the running label cleared and the previous clock or graph
   returned, including the Offline indicator when disconnected.

### Desktop organization for room-specific settings

- Home shows the timer, alerts and source health. Sources keeps one connection
  per service even when several rooms use it.
- Named tiles show each room's display and routed activity side by side.
  Select a tile to edit the prism or choose Shared defaults under Prisms.
- Test signals start on desktop only. Changing destinations clears the test.
- Sources → Pets & outages controls activity pets and the duration of
  disconnect notices. Health-only watchers can support a pet once they
  provide a reliable activity signal. Keep physical link loss separate.
- Keep firmware compatibility and reconnect details with the selected device.
  Track available space in both update slots before adding more bundled art.

## Reuse and attribution

The two MakerSteele repositories list MIT licenses. Desk-buddy's firmware, bridge, tooling and enclosure use MIT, while Lump's character, drawings, baked animation and sounds have a separate [CC BY-NC 4.0 license](https://github.com/joebentham/desk-buddy/blob/f8c5750c0ecd14d636c368f632f75a2f02d2f28e/LICENSE-ART.md). Preserve applicable notices and third-party dependency licenses if code is incorporated. Keep the animation renderer independent of the character assets so an original character can be used later.

The desktop code and original robot artwork are original. Diogenes derives from the user's existing custom pet and approved redesign. The prism display configuration adapts MIT-licensed code from desk-buddy; no Lump artwork was copied. The repository contains the runnable prototype and a curated artwork export; private pet records and production archives remain local. Hardware testing is limited to the scope in the [hardware proof](../firmware/prism_test/README.md); the integration sections above describe work still to be done.
