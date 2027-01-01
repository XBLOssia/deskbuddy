"""Service-specific appearance and one notice window per continuous outage."""

from dataclasses import dataclass, field

from .connectivity import ConnectionIssue


PETS = {"default": "Shared pet", "robot": "Original robot", "diogenes": "Diogenes"}
MODES = {"silent": "Silent", "badge": "Corner badge", "brief": "Brief notice · 5 sec",
         "stay": "Stay visible"}
PET_SOURCES = ("codex", "claude", "comfyui", "calendar", "name", "timer")
DEFAULT_MODES = {"network": "brief", "codex": "brief", "comfyui": "silent", "studio": "badge"}
SERVICES = {"network": None, "codex": "Codex", "comfyui": "ComfyUI", "studio": "LM Studio"}
# The four low bits in a V13 frame. Keep the same priority on both displays.
BADGES = {"network": (1, "NET"), "codex": (2, "CX"), "comfyui": (4, "CUI"), "studio": (8, "LM")}
PET_FLAGS = {"default": 0, "robot": 16, "diogenes": 32}
BRIEF_SECONDS = 5


@dataclass
class ServiceOptions:
    pets: dict = field(default_factory=dict)
    modes: dict = field(default_factory=dict)

    @classmethod
    def restore(cls, data):
        if not isinstance(data, dict) or data.keys() - {"pets", "modes"}:
            raise ValueError("Invalid service settings.")
        result = cls()
        for name, sources, choices in (("pets", PET_SOURCES, PETS), ("modes", SERVICES, MODES)):
            values = data.get(name, {})
            if not isinstance(values, dict) or any(
                    key not in sources or not isinstance(value, str) or value not in choices
                    for key, value in values.items()):
                raise ValueError("Invalid service setting.")
            getattr(result, name).update(values)
        return result

    def mode(self, source):
        return self.modes.get(source, DEFAULT_MODES[source])


class OutageTracker:
    """Sample before room routing. Muting, activity and previews never restart the deadline."""

    def __init__(self):
        self.since = {}

    def observe(self, options, now, **reports):
        notices = []
        for key in SERVICES:
            value = reports.get(key)
            if value is True or key not in reports:
                self.since.pop(key, None)
            if value is not False:
                continue
            start = self.since.setdefault(key, now)
            mode = options.mode(key)
            if mode == "silent":
                continue
            if mode == "brief" and now - start >= BRIEF_SECONDS:
                mode = "badge"
            notices.append((key, mode))
        return tuple(notices)


def present_outages(model, notices, muted=(), blocked=False, test_timer=False, attention=None):
    """Choose one foreground notice and collapse the rest without suppressing actual work."""
    model.connection_issue = None
    model.service_badges = 0
    busy = (model.counts()[0] or model.waiting_test_approval() or model.timer.running or test_timer or model.comfyui_work
            or (attention or model.attention()).foreground)
    for source, mode in notices:
        if source in muted:
            continue
        if not blocked and not busy and mode != "badge" and not model.connection_issue:
            model.connection_issue = ConnectionIssue(SERVICES[source])
        else:
            model.service_badges |= BADGES[source][0]


def activity_pet(model, state, attention):
    """Use the winning event after filtering a room, never a parked notification."""
    current = attention.foreground
    if current and current.kind in ("timer", "name", "calendar"):
        key = current.kind
    elif state.startswith("CLAUDE "):
        key = "claude"
    elif state in ("COMFYUI WORKING", "COMFYUI QUEUED"):
        key = "comfyui"
    elif state in ("IDLE", "NO INTERNET") or state.endswith(" OFFLINE"):
        return "default"
    elif state == "TIMER RUNNING" or (model.timer.running and not model.counts()[0]
                                     and not current and state.startswith("WORKING /")):
        key = "timer"
    else:
        key = "codex"
    return model.services.pets.get(key, "default")
