"""Codex-side command hook and explicit installer for the Windows pilot."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import shlex
import socket
import sys

if __package__:
    from .codex_activity import HOOK_EVENTS, activity_event, matches_project, write_json
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from codex_activity import HOOK_EVENTS, activity_event, matches_project, write_json


def forward(endpoint, scope, payload):
    event = activity_event(payload)
    if event is None:
        return
    target = json.loads(endpoint.read_text(encoding="utf-8"))
    if target.get("mode") == "thread":
        if event[1] != target.get("thread_id"):
            return
    elif target.get("mode") != scope or (
            scope == "project" and not matches_project(payload.get("cwd"), target["project"], target["git_common_dir"])):
        return
    port, token = target["port"], target["token"]
    if type(port) is not int or not 1 <= port <= 65535 or not isinstance(token, str):
        return
    name, session, turn = event
    sanitized = {"hook_event_name": name, "session_id": session, "turn_id": turn, "token": token}
    with socket.create_connection(("127.0.0.1", port), timeout=0.35) as connection:
        connection.sendall((json.dumps(sanitized) + "\n").encode("ascii"))


def run_hook(endpoint, scope):
    try:
        raw = sys.stdin.buffer.read(2_000_001)
        if len(raw) <= 2_000_000:
            forward(endpoint, scope, json.loads(raw))
    except (OSError, ValueError, AttributeError, KeyError, RuntimeError):
        pass
    print("{}")


def _hook_commands(interpreter, script, endpoint, scope, *, windows):
    legacy = f'{interpreter} -I "{script}" run "{endpoint}" {scope}'
    arguments = (interpreter, "-I", script, "run", str(endpoint), scope)
    windows_encoded = (
        any(c.isspace() for c in interpreter) or
        any(c in value for value in (interpreter, script, str(endpoint)) for c in '"$%\r\n`&')
    )
    if not windows:
        command = shlex.join(arguments)
    elif windows_encoded or not re.fullmatch(r"[A-Za-z0-9_:/\\.\-]+", interpreter) or "!" in script + str(endpoint):
        # Keep the absolute interpreter and safely pass paths that would be
        # parsed differently by the two Windows hook shells.
        invocation = "& " + " ".join("'" + value.replace("'", "''") + "'" for value in arguments)
        encoded = base64.b64encode(invocation.encode("utf-16-le")).decode("ascii")
        command = f"powershell.exe -NoProfile -EncodedCommand {encoded}"
    else:
        command = legacy
    return command, legacy


def configure_hooks(destination, endpoint, scope, remove=False):
    try:
        data = json.loads(destination.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        if remove:
            return False
        data = {}
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise ValueError("The existing hooks file needs a hooks object.")
    hooks = data.setdefault("hooks", {})
    command, legacy = _hook_commands(str(Path(sys.executable).resolve()),
                                     str(Path(__file__).resolve()), endpoint, scope, windows=os.name == "nt")
    addition = {"hooks": [{"type": "command", "command": command, "timeout": 3}]}
    old_group = {"hooks": [{"type": "command", "command": legacy, "timeout": 3}]}
    changes = False
    for event in HOOK_EVENTS:
        groups = hooks.get(event, [])
        if not isinstance(groups, list):
            raise ValueError("An existing Codex hook event needs a list.")
        if remove:
            updated = [group for group in groups if group not in (addition, old_group)]
        elif addition in groups:
            updated = [group for group in groups if group == addition or group != old_group]
        elif old_group in groups:
            updated = [addition if group == old_group else group for group in groups]
        else:
            updated = [*groups, addition]
        if updated == groups:
            continue
        if updated:
            hooks[event] = updated
        else:
            hooks.pop(event, None)
        changes = True
    if changes:
        write_json(destination, data)
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    run = commands.add_parser("run")
    run.add_argument("endpoint", type=Path)
    run.add_argument("scope", choices=("project", "profile"))
    for action in ("install", "remove"):
        command = commands.add_parser(action)
        target = command.add_mutually_exclusive_group(required=True)
        target.add_argument("--project", type=Path, help="Local Codex project's root folder")
        target.add_argument("--profile", action="store_true", help="Windows user's local Codex profile")
        command.add_argument("--state-dir", type=Path, default=Path(__file__).resolve().parents[1] / ".local")
    args = parser.parse_args()
    if args.action == "run":
        run_hook(args.endpoint, args.scope)
        return
    try:
        if args.project is not None:
            if not args.project.is_dir():
                parser.error("The project folder is unavailable.")
            scope, directory = "project", args.project.resolve() / ".codex"
        else:
            default = Path.home() / ".codex"
            scope, directory = "profile", Path(os.environ.get("CODEX_HOME") or default)
        changed = configure_hooks(directory / "hooks.json", args.state_dir.resolve() / "codex-endpoint.json",
                                  scope, remove=args.action == "remove")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.action == "remove":
        print("Removed Desk Buddy hooks." if changed else "No matching Desk Buddy hooks.")
    else:
        print("Desk Buddy hooks registered." if changed else "Desk Buddy hooks already registered.")
        print("Review and trust the hooks in Codex before testing.")


if __name__ == "__main__":
    main()
