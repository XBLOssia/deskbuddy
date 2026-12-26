"""Display-independent state shared by the desktop and future prism output."""

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import re
import secrets
import time

from .idle_clock import ClockOptions
from .idle_graphs import GRAPH_MODES
from .carousel import CarouselOptions
from .alert_rules import AlertRules
from .quiet_hours import QuietHours


PRIORITY = {"name": 0, "timer": 0, "calendar": 0, "input": 1, "reply": 2}
REPLY_FOREGROUND_SECONDS = 15
INPUT_STATUSES = {"approval", "question"}
DEFAULT_IDLE_SLEEP_MINUTES = 5
MAX_IDLE_SLEEP_MINUTES = 1440
SESSION_LABELS = {
    "working": "Working",
    "approval": "Approval requested",
    "question": "Answer requested",
    "ready": "Reply ready",
    "interrupted": "Interrupted",
}


def elapsed_time():
    # Windows monotonic time includes sleep. Use the suspend-aware clock on
    # platforms where Python exposes it separately.
    if hasattr(time, "CLOCK_BOOTTIME"):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


def new_countdown_run():
    return f"{secrets.randbelow((1 << 64) - 1) + 1:016x}"


@dataclass
class Alert:
    key: str
    kind: str
    title: str
    detail: str
    created: float
    simulated: bool = False
    count: int = 1
    session_id: str | None = None

    @property
    def dismissible(self):
        return self.kind != "input" or self.simulated


@dataclass
class Attention:
    pending: list[Alert]
    foreground: Alert | None
    parked_replies: list[Alert]


@dataclass
class Session:
    label: str
    turn: int | str
    status: str
    simulated: bool = True


@dataclass
class Timer:
    label: str = "A little focused time"
    mode: str = "down"
    duration: float = 25 * 60
    value: float = 25 * 60
    anchor: float | None = None
    running: bool = False
    finished: bool = False

    def reading(self, now):
        if not self.running:
            return self.value
        elapsed = max(0.0, now - self.anchor)
        return max(0.0, self.value - elapsed) if self.mode == "down" else self.value + elapsed


class Model:
    def __init__(self, clock=None, *, timer_clock=None):
        self.clock = time.time if clock is None else clock
        if timer_clock is None:
            timer_clock = elapsed_time if clock is None else clock
        self.timer_clock = timer_clock
        self.timer = Timer()
        self.countdown_run = None
        self.alerts: list[Alert] = []
        self.sessions: dict[str, Session] = {}
        self.claude_turn = 0
        self.closed_codex_sessions: set[str] = set()
        self.seen_codex_turns: set[tuple[str, str]] = set()
        self.codex_usage = None
        self.comfyui_port = 0
        self.lm_studio_port = 0
        self.comfyui = None
        self.connection_issue = None
        self.service_health = None
        self.usage_closed_working = False
        self.usage_recovering = False
        self.reduced_motion = False
        self.prism_pulses = False
        self.quiet_hours = QuietHours()
        self.prism_idle_sleep = False
        self.prism_idle_minutes = DEFAULT_IDLE_SLEEP_MINUTES
        self.idle_clock = ClockOptions()
        self.idle_graph = ""
        self.default_graph = ""
        self.carousel = CarouselOptions()
        self.alert_rules = AlertRules()
        self.keep_default_display = False

    def notify(self, key, kind, title, detail, simulated=False, *, session_id=None):
        if kind not in PRIORITY:
            raise ValueError("Unknown alert kind")
        existing = next((a for a in self.alerts if a.key == key), None)
        if existing:
            existing.count += 1
            return
        self.alerts.append(Alert(key, kind, title, detail, self.clock(), simulated, session_id=session_id))

    def queue(self):
        return sorted(self.alerts, key=lambda a: (PRIORITY[a.kind], a.created))

    def attention(self, now=None):
        now = self.clock() if now is None else now
        pending = self.queue()
        replies = [alert for alert in pending if alert.kind == "reply"]
        cutoff = now - REPLY_FOREGROUND_SECONDS
        parked = [alert for alert in replies if alert.created <= cutoff]
        current = next((alert for alert in pending if PRIORITY[alert.kind] == 0), None)
        if current is None:
            # A fresh reply may briefly interrupt a blocking input request.
            current = next((alert for alert in reversed(replies) if alert.created > cutoff), None)
        if current is None:
            current = next((alert for alert in pending if alert.kind == "input"), None)
        return Attention(pending, current, parked)

    def acknowledge(self, key):
        # Dismissing an input notice never grants approval or changes its session.
        if any(alert.key == key and not alert.dismissible for alert in self.alerts):
            return False
        return self._remove_alert(key)

    def dismiss_all(self):
        count = len(self.alerts)
        self.alerts = [alert for alert in self.alerts if not alert.dismissible]
        return count != len(self.alerts)

    def _remove_alert(self, key):
        count = len(self.alerts)
        self.alerts = [a for a in self.alerts if a.key != key]
        return count != len(self.alerts)

    def test_name(self):
        self.notify("demo:name", "name", "Someone may be calling you",
                    "Test name alert. This notice was triggered from Desk Buddy.", True)

    def heard_name(self):
        self.notify("live:name", "name", "Someone may be calling you",
                    "Desk Buddy detected the configured name on the selected microphone.")

    def test_calendar(self):
        self.notify("demo:calendar", "calendar", "Calendar event",
                    "This is a simulated calendar alert.", True)

    def update_session(self, session_id, label, turn, status):
        if status not in SESSION_LABELS:
            raise ValueError("Unknown session status")
        previous = self.sessions.get(session_id)
        if previous and (turn < previous.turn or (turn == previous.turn and status == previous.status)):
            return False
        self.sessions[session_id] = Session(label, turn, status)
        prefix = f"demo:session:{session_id}:"
        self.alerts = [a for a in self.alerts if a.kind == "reply" or not a.key.startswith(prefix)]
        if status in INPUT_STATUSES or status == "ready":
            title = SESSION_LABELS[status]
            detail = f"{label} · simulated activity"
            if status in INPUT_STATUSES:
                detail += " · resolve this request in Alert queue."
            self.notify(f"{prefix}{turn}:{status}", "reply" if status == "ready" else "input",
                        title, detail, True, session_id=session_id)
        return True

    def waiting_test_inputs(self):
        return {key: session for key, session in self.sessions.items()
                if session.simulated and session.status in INPUT_STATUSES}

    def resolve_test_input(self, session_id):
        session = self.sessions.get(session_id)
        if session is None or not session.simulated or session.status not in INPUT_STATUSES:
            return False
        return self.update_session(session_id, session.label, session.turn, "working")

    def clear_simulations(self):
        self.sessions = {key: value for key, value in self.sessions.items() if not value.simulated}
        self.alerts = [a for a in self.alerts if not a.simulated]

    def codex_event(self, event, session_id, turn):
        key = f"codex:{session_id}"
        identity = key, turn
        if event in ("QuestionOpened", "QuestionResolved", "ApprovalOpened", "ApprovalResolved"):
            approval = event.startswith("Approval")
            request_key = f"{key}:approval" if approval else f"{key}:question:{turn}"
            if event.endswith("Resolved"):
                return self._remove_alert(request_key)
            if any(alert.key == request_key for alert in self.alerts):
                return False
            detail = "Approve or deny the pending request in Codex." if approval else "Answer the pending question in Codex."
            self.notify(request_key, "input", "Input needed", detail, session_id=key)
            return True
        if event in ("QuestionsCleared", "SessionEnd"):
            count = len(self.alerts)
            self.alerts = [alert for alert in self.alerts if alert.kind != "input" or alert.session_id != key]
            changed = count != len(self.alerts)
            if event == "QuestionsCleared":
                return changed
            self.closed_codex_sessions.add(key)
            return self.sessions.pop(key, None) is not None or changed
        if event == "ReplyRead":
            return self.acknowledge(f"{key}:{turn}")
        previous = self.sessions.get(key)
        if event == "UserPromptSubmit":
            if identity in self.seen_codex_turns:
                return False
            self.closed_codex_sessions.discard(key)
            status = "working"
        else:
            if key in self.closed_codex_sessions:
                return False
            if previous and previous.status == "working":
                if previous.turn != turn:
                    # A late start for this finished turn must not replace
                    # the turn that is already running.
                    self.seen_codex_turns.add(identity)
                    return False
            elif identity in self.seen_codex_turns:
                return False
            status = {"Stop": "ready", "Interrupt": "interrupted", "TurnEnded": None}[event]
        self.seen_codex_turns.add(identity)
        if status is None:
            return self.sessions.pop(key, None) is not None
        self.sessions[key] = Session("Codex", turn, status, simulated=False)
        if status == "ready":
            self.notify(f"{key}:{turn}", "reply", "Codex reply ready", "A Codex turn has ended.")
        return True

    def clear_codex_activity(self):
        self.sessions = {key: value for key, value in self.sessions.items() if not key.startswith("codex:")}
        self.alerts = [alert for alert in self.alerts if not alert.key.startswith("codex:")]
        self.closed_codex_sessions.clear()
        self.seen_codex_turns.clear()

    def claude_event(self, event, session_id):
        key = f"claude:{session_id}"
        previous = self.sessions.get(key)
        if event == "SessionEnd":
            return self.sessions.pop(key, None) is not None
        if event == "UserPromptSubmit":
            if previous and previous.status == "working":
                return False
            self.claude_turn += 1
            self.sessions[key] = Session("Claude", self.claude_turn, "working", simulated=False)
            return True
        if not previous or previous.status != "working":
            return False
        if event == "Stop":
            previous.status = "ready"
            self.notify(f"{key}:{previous.turn}", "reply", "Claude reply ready", "A Claude Code turn has ended.",
                        session_id=key)
            return True
        if event in ("Interrupt", "StopFailure"):
            previous.status = "interrupted"
            return True
        return False

    def clear_claude_activity(self):
        self.sessions = {key: value for key, value in self.sessions.items() if not key.startswith("claude:")}
        self.alerts = [alert for alert in self.alerts if not alert.key.startswith("claude:")]

    def working_assistant(self):
        active = {s.label for s in self.sessions.values() if s.status == "working" and not s.simulated}
        exhausted = self.codex_usage and self.codex_usage.level == "exhausted"
        if "Codex" in active and not (exhausted and "Claude" in active):
            return "Codex"
        return "Claude" if "Claude" in active else None

    def interrupted_assistant(self):
        for source in ("Claude", "Codex"):
            if any(s.label == source and s.status == "interrupted" and not s.simulated
                   for s in self.sessions.values()):
                return source
        return None

    def codex_working_turns(self):
        return {key.removeprefix("codex:"): session.turn for key, session in self.sessions.items()
                if key.startswith("codex:") and not session.simulated and session.status == "working"}

    def counts(self):
        values = list(self.sessions.values())
        return (
            sum(s.status == "working" for s in values),
            sum(s.status in INPUT_STATUSES for s in values) +
            sum(a.kind == "input" and not a.simulated for a in self.alerts),
            sum(a.kind == "reply" for a in self.alerts),
        )

    @property
    def comfyui_work(self):
        return bool(self.comfyui and (self.comfyui.running or self.comfyui.queued))

    def mood(self, attention=None):
        current = (attention or self.attention()).foreground
        if current:
            return {"name": "name", "input": "attention", "calendar": "attention",
                    "timer": "done", "reply": "done"}[current.kind]
        working, waiting, _ = self.counts()
        if waiting:
            return "attention"
        if self.connection_issue:
            return "connection"
        if self.working_assistant() == "Claude":
            return "working"
        if self.codex_usage and self.codex_usage.level == "exhausted":
            return "exhausted"
        if self.usage_recovering:
            return "recovery"
        return "working" if working or self.timer.running or self.comfyui_work else "idle"

    def status(self, attention=None):
        current = (attention or self.attention()).foreground
        if current:
            return current.title
        working, waiting, _ = self.counts()
        if waiting:
            return "Demo session still needs input"
        if self.connection_issue:
            return self.connection_issue.label
        source = self.working_assistant()
        if source == "Claude":
            return "Claude is working"
        if self.codex_usage and self.codex_usage.level == "exhausted":
            return self.codex_usage.label
        if self.usage_recovering:
            return ("Test · " if self.codex_usage and self.codex_usage.simulated else "") + "Codex usage restored"
        if source == "Codex":
            return "Codex is working"
        if working:
            return "Working · simulated AI activity"
        if self.timer.running:
            return "Your timer is running"
        if self.comfyui_work:
            return "ComfyUI is working" if self.comfyui.running else "ComfyUI has queued jobs"
        interrupted = self.interrupted_assistant()
        if interrupted:
            return f"{interrupted} turn interrupted"
        return "Ready when you are"

    def configure_timer(self, label, minutes, mode):
        if self.timer.running or self.timer.finished:
            raise ValueError("Reset the timer before changing its setup.")
        if mode not in ("up", "down"):
            raise ValueError("Choose countdown or count up.")
        if not math.isfinite(minutes) or not 0 < minutes <= 1440:
            raise ValueError("Enter a duration between 0 and 1,440 minutes.")
        duration = minutes * 60
        self.timer = Timer(label.strip()[:100] or "Focused time", mode, duration,
                           duration if mode == "down" else 0)

    def start_timer(self):
        if self.timer.finished:
            raise ValueError("Reset the finished timer to start again.")
        if not self.timer.running:
            self.timer.anchor = self.timer_clock()
            self.timer.running = True
            if self.timer.mode == "down":
                self.countdown_run = new_countdown_run()

    def timer_reading(self):
        return self.timer.reading(self.timer_clock())

    def pause_timer(self):
        now = self.timer_clock()
        self.tick(now)
        if self.timer.running:
            self.timer.value = self.timer.reading(now)
            self.timer.anchor = None
            self.timer.running = False
            self.countdown_run = None

    def reset_timer(self):
        t = self.timer
        self.timer = Timer(t.label, t.mode, t.duration, t.duration if t.mode == "down" else 0)
        self.countdown_run = None
        self.acknowledge("timer:finished")

    def finish_countdown(self, run):
        t = self.timer
        if not run or run != self.countdown_run or not t.running or t.mode != "down":
            return False
        return self._complete_countdown()

    def _complete_countdown(self):
        t = self.timer
        t.value, t.anchor, t.running, t.finished = 0, None, False, True
        self.countdown_run = None
        self.notify("timer:finished", "timer", "Time is up", f"{t.label} · timer finished")
        return True

    def tick(self, now=None):
        t = self.timer
        if t.running and t.mode == "down" and t.reading(self.timer_clock() if now is None else now) <= 0:
            return self._complete_countdown()
        return False

    def snapshot(self):
        timer = asdict(self.timer)
        if self.timer.running:
            # Save a wall-clock checkpoint so the existing format still works
            # across process restarts and PC reboots.
            timer["value"] = self.timer_reading()
            timer["anchor"] = self.clock()
        # Only timer completions persist. Codex and demo activity start fresh.
        return {"version": 1, "timer": timer, "countdown_run": self.countdown_run,
                "alerts": [asdict(a) for a in self.alerts if a.kind == "timer" and not a.simulated],
                "reduced_motion": self.reduced_motion, "prism_pulses": self.prism_pulses,
                "quiet_hours": asdict(self.quiet_hours),
                "prism_idle_sleep": self.prism_idle_sleep, "prism_idle_minutes": self.prism_idle_minutes,
                "idle_clock": asdict(self.idle_clock), "idle_graph": self.idle_graph,
                "default_graph": self.default_graph,
                "carousel": asdict(self.carousel), "keep_default_display": self.keep_default_display,
                "alert_rules": asdict(self.alert_rules),
                "comfyui_port": self.comfyui_port, "lm_studio_port": self.lm_studio_port}

    @classmethod
    def restore(cls, data, clock=None, *, timer_clock=None):
        if not isinstance(data, dict) or data.get("version") != 1:
            raise ValueError("Unsupported saved state")
        t = data.get("timer")
        if not isinstance(t, dict) or set(t) != set(Timer.__dataclass_fields__):
            raise ValueError("Invalid saved timer")
        if not isinstance(t["label"], str) or len(t["label"]) > 100 or t["mode"] not in ("down", "up"):
            raise ValueError("Invalid saved timer label or mode")
        for field in ("duration", "value"):
            if type(t[field]) not in (int, float) or not math.isfinite(t[field]) or t[field] < 0:
                raise ValueError("Invalid saved timer value")
        if not 0 < t["duration"] <= 86400:
            raise ValueError("Invalid saved timer duration")
        if type(t["running"]) is not bool or type(t["finished"]) is not bool:
            raise ValueError("Invalid saved timer flags")
        anchor = t["anchor"]
        if anchor is not None and (type(anchor) not in (int, float) or not math.isfinite(anchor)):
            raise ValueError("Invalid saved deadline")
        if t["running"] != (anchor is not None) or (t["running"] and t["finished"]):
            raise ValueError("Inconsistent saved timer")
        if t["mode"] == "down" and t["value"] > t["duration"]:
            raise ValueError("Invalid remaining duration")
        alerts = data.get("alerts", [])
        if not isinstance(alerts, list) or len(alerts) > 20:
            raise ValueError("Invalid saved alerts")
        model = cls(clock, timer_clock=timer_clock)
        model.timer = Timer(**t)
        run = data.get("countdown_run")
        if run is not None and (not isinstance(run, str) or not re.fullmatch("[0-9a-f]{16}", run) or not int(run, 16)):
            raise ValueError("Invalid saved countdown identity")
        if model.timer.running:
            elapsed = max(0, model.clock() - anchor)
            model.timer.anchor = model.timer_clock() - elapsed
            if model.timer.mode == "down":
                model.countdown_run = run or new_countdown_run()
        for a in alerts:
            # Only actual timer completion notices are persisted in this prototype.
            if (not isinstance(a, dict) or a.get("key") != "timer:finished"
                    or a.get("kind") != "timer" or a.get("simulated") is not False):
                raise ValueError("Invalid saved alert")
            if t["finished"] and not any(x.key == "timer:finished" for x in model.alerts):
                model.notify("timer:finished", "timer", "Time is up", f"{t['label']} · timer finished")
        motion = data.get("reduced_motion", model.reduced_motion)
        if type(motion) is not bool:
            raise ValueError("Invalid motion preference")
        model.reduced_motion = motion
        pulses = data.get("prism_pulses", False)
        if type(pulses) is not bool:
            raise ValueError("Invalid prism pulse preference")
        model.prism_pulses = pulses
        model.quiet_hours = QuietHours.restore(data.get("quiet_hours", {}))
        idle_sleep = data.get("prism_idle_sleep", False)
        idle_minutes = data.get("prism_idle_minutes", DEFAULT_IDLE_SLEEP_MINUTES)
        if (type(idle_sleep) is not bool or type(idle_minutes) is not int or
                not 1 <= idle_minutes <= MAX_IDLE_SLEEP_MINUTES):
            raise ValueError("Invalid prism idle sleep settings")
        model.prism_idle_sleep, model.prism_idle_minutes = idle_sleep, idle_minutes
        model.idle_clock = ClockOptions.restore(data.get("idle_clock", {}))
        graph = data.get("idle_graph", "")
        if not isinstance(graph, str) or (graph and graph not in GRAPH_MODES) or (graph and idle_sleep):
            raise ValueError("Invalid idle graph setting")
        model.idle_graph = graph
        default_graph = data.get("default_graph", "")
        if not isinstance(default_graph, str) or (default_graph and default_graph not in GRAPH_MODES):
            raise ValueError("Invalid default graph setting")
        model.default_graph = default_graph
        model.carousel = CarouselOptions.restore(data.get("carousel", {}))
        model.alert_rules = AlertRules.restore(data.get("alert_rules", {}))
        keep_default = data.get("keep_default_display", False)
        if type(keep_default) is not bool or (keep_default and (idle_sleep or graph)):
            raise ValueError("Invalid keep-default display setting")
        model.keep_default_display = keep_default
        port = data.get("comfyui_port", 0)
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError("Invalid ComfyUI port")
        model.comfyui_port = port
        lm_port = data.get("lm_studio_port", 0)
        if type(lm_port) is not int or not 0 <= lm_port <= 65535:
            raise ValueError("Invalid LM Studio port")
        model.lm_studio_port = lm_port
        model.tick()
        return model


def load_state(path, clock=None, *, timer_clock=None):
    path = Path(path)
    if not path.exists():
        return Model(clock, timer_clock=timer_clock)
    if path.stat().st_size > 1_000_000:
        raise ValueError("Saved state is too large")
    return Model.restore(json.loads(path.read_text(encoding="utf-8")), clock, timer_clock=timer_clock)


def save_state(path, model, *, snapshot=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    if snapshot is None:
        snapshot = model.snapshot()
    temporary.write_text(json.dumps(snapshot, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)
