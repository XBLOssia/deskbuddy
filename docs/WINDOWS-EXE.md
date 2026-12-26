# Windows executable

The executable is a portable, local build. Place `Desk Buddy.exe` in the project
root to use the existing `.local` settings, imported pets and prism pairing; a
copy in a different writable folder uses that folder's own `.local` directory.
No Python installation is needed to run a built executable. Keep the file in a
writable location; protected folders such as Program Files need a different
data-location design.

To build from source on Windows with Python 3.10 or newer, install the build
dependencies into the project's ignored tools directory:

```powershell
python -m pip install --target .local/packaging-tools PyInstaller==6.22.3 astral==3.2 tzdata pyserial websockets==16.0 pystray==0.19.5 Pillow
```

Run `.\packaging\build_exe.ps1` from PowerShell in the
project root. It builds `Desk Buddy.exe` beside the source files; add `-Force`
to replace an existing build after closing it. Use `-Preview` to build
`Desk Buddy Preview.exe` beside the main executable. Both use the same local
settings in the project root. Launching either updated executable or the
source app again in the same Windows session reopens the running window.
Quit the existing app to switch builds. Close older builds before upgrading
because they can still send conflicting status updates.
Use `-Stage` to build a new executable without replacing the current copy.
The script prints the staged executable path.
Build intermediates stay under
`.local/packaging/`. The executable and build outputs are not committed.

For an executable with offline name recognition, install the tools in the
[name alert setup guide](PROTOTYPE.md#local-name-alerts) and add
`-WithNameAlerts` when building. The speech model is loaded from the
executable's `.local/vosk-model-small-en-us-0.15` folder at runtime.

For Google Calendar support, install the tools in the [calendar setup guide](PROTOTYPE.md#google-calendar-sync)
and add `-WithGoogleCalendar` when building. The user chooses their OAuth client
JSON after launch.

The build uses an explicit allowlist of public bundled pet assets; local
settings, pairing keys, imported pets, production archives and artwork source
files are not deliberately bundled. Astral, IANA time-zone data and pyserial
are included for the schedule and USB setup controls. The bundle includes
WebSocket support for experimental shared App Server approvals. The feature uses the local
Codex CLI from the Windows PATH. The bundle also supports the Windows tray.
The portable EXE is a
local prototype, not a signed installer or published release.

On the test PC, Windows Application Control blocked one earlier unsigned
build. The user later reported that the desktop app launched. The square
sprite preview executable passed the bundled dependency and UI checks,
including selecting Symbol and opening the setup and brightness dialogs.
Microsoft recommends signing application code with a certificate from its
[Trusted Root Program](https://learn.microsoft.com/en-us/windows/security/application-security/application-control/smart-app-control).
Code signing and a signed installer are not set up by this project. The source
launcher remains available on that system; no security settings were changed.
