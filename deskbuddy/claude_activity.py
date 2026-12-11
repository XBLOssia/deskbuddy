"""Opt-in project hooks for local Claude Code sessions on Windows."""

import json
from pathlib import Path

from .codex_activity import ActivityReceiver, ActivityScope, IDENTIFIER, write_json


CLAUDE_EVENTS = ("UserPromptSubmit", "Stop", "Interrupt", "StopFailure", "SessionEnd")
HOOK_LABEL = "Send activity to Desk Buddy"


def claude_event(data):
    event, session = data.get("hook_event_name"), data.get("session_id")
    if event in CLAUDE_EVENTS and isinstance(session, str) and IDENTIFIER.fullmatch(session):
        return event, session
    return None


def receiver(endpoint, project):
    return ActivityReceiver(endpoint, ActivityScope("project", str(project)), project_event=claude_event)


def hook_command(endpoint):
    path = str(endpoint).replace("'", "''")
    # Keep the hook self-contained so the packaged companion can install it
    # without a separate Python installation. Forward only the scope and IDs.
    return r"""& {
  $ErrorActionPreference = 'Stop'
  $ProgressPreference = 'SilentlyContinue'
  try {
    $targetPath = '__ENDPOINT__'
    if (!(Test-Path -LiteralPath $targetPath -PathType Leaf)) { return }
    $target = Get-Content -LiteralPath $targetPath -Raw | ConvertFrom-Json
    $buffer = New-Object 'char[]' 2000001
    $length = [Console]::In.ReadBlock($buffer, 0, $buffer.Length)
    if ($length -eq 0 -or $length -eq $buffer.Length) { return }
    $event = [string]::new($buffer, 0, $length) | ConvertFrom-Json
    if ($event.agent_id) { return }
    $packet = @{hook_event_name=$event.hook_event_name; session_id=$event.session_id
                cwd=$event.cwd; token=$target.token} | ConvertTo-Json -Compress
    $bytes = [Text.Encoding]::UTF8.GetBytes($packet + [char]10)
    if ($bytes.Length -gt 4096) { return }
    $link = [Net.Sockets.TcpClient]::new()
    try {
      $port = [int]$target.port
      if ($port -lt 1 -or $port -gt 65535) { return }
      if (!$link.ConnectAsync('127.0.0.1', $port).Wait(350)) { return }
      $link.SendTimeout = 350
      $link.GetStream().Write($bytes, 0, $bytes.Length)
    } finally { $link.Dispose() }
  } catch { }
}""".replace("__ENDPOINT__", path)


def configure_hooks(project, endpoint, *, remove=False):
    destination = Path(project) / ".claude" / "settings.local.json"
    try:
        data = json.loads(destination.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        if remove:
            return False
        data = {}
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise ValueError("The local Claude settings need a hooks object.")
    hooks = data.setdefault("hooks", {})
    handler = {"type": "command", "shell": "powershell", "command": hook_command(endpoint),
               "timeout": 3, "onFailure": "continue", "statusMessage": HOOK_LABEL}
    endpoint_marker = "$targetPath = '" + str(endpoint).replace("'", "''") + "'"
    changed = False
    for event in CLAUDE_EVENTS:
        original = hooks.get(event, [])
        if not isinstance(original, list):
            raise ValueError("Each Claude hook event needs a list.")
        groups = []
        for group in original:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                raise ValueError("Each Claude hook group needs a hooks list.")
            retained = [item for item in group["hooks"] if not (
                isinstance(item, dict) and item.get("statusMessage") == HOOK_LABEL
                and item.get("shell") == "powershell"
                and endpoint_marker in str(item.get("command", ""))
                and "hook_event_name=$event.hook_event_name" in str(item.get("command", ""))
            )]
            if retained or not group["hooks"]:
                groups.append({**group, "hooks": retained})
        if not remove:
            groups.append({"hooks": [handler]})
        if groups != original:
            if groups:
                hooks[event] = groups
            else:
                hooks.pop(event, None)
            changed = True
    if changed:
        write_json(destination, data)
    return changed
