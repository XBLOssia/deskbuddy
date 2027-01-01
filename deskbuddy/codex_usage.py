"""Read usage from the signed-in local Codex profile without storing account data."""

from dataclasses import dataclass
import json
from queue import Empty, SimpleQueue
import subprocess
import threading
import time

from .codex_approvals import codex_cli


WARNING_PERCENT = 90
POLL_SECONDS = 60
RETRY_SECONDS = 15
RECOVERY_SECONDS = 2.3
HARD_LIMITS = {
    "workspace_owner_credits_depleted", "workspace_member_credits_depleted",
    "workspace_owner_usage_limit_reached", "workspace_member_usage_limit_reached",
}


@dataclass(frozen=True)
class UsageReading:
    level: str
    remaining: int | None = None
    credits_available: bool = False
    simulated: bool = False
    available: bool = False

    @property
    def label(self):
        prefix = "Test · " if self.simulated else ""
        if self.level == "exhausted":
            return prefix + "Codex out of usage"
        if self.level != "near":
            return ""
        if self.remaining == 0 and self.credits_available:
            return prefix + "Included Codex usage used up · credits available"
        return prefix + f"Codex usage low · {self.remaining}% remaining"

    @property
    def prism_label(self):
        if self.level == "exhausted":
            return "USAGE OUT TEST" if self.simulated else "CODEX OUT OF USAGE"
        if self.level == "near":
            return "USAGE LOW TEST" if self.simulated else "CODEX NEAR LIMIT"
        return None


class UsageTransition:
    """Keep one closing pose per block and play recovery after a positive reading."""

    def __init__(self):
        self.closed_working = None
        self.exhausted_since = None
        self.recovery_until = 0.0

    def observe(self, reading, working, now):
        if reading is None:
            return False
        if reading.level == "exhausted":
            if self.closed_working is None:
                self.closed_working = working
                self.exhausted_since = now
            self.recovery_until = 0.0
        elif reading.available and self.closed_working is not None:
            self.closed_working = None
            self.exhausted_since = None
            self.recovery_until = now + RECOVERY_SECONDS
        return reading.available and now < self.recovery_until


@dataclass(frozen=True)
class UsageProbe:
    reachable: bool | None = None
    reading: UsageReading | None = None


def parse_usage(result, *, now=None):
    if not isinstance(result, dict):
        return None
    buckets = result.get("rateLimitsByLimitId")
    bucket = buckets.get("codex") if isinstance(buckets, dict) else None
    if not isinstance(bucket, dict):
        bucket = result.get("rateLimits")
        if not isinstance(bucket, dict) or bucket.get("limitId") not in (None, "codex"):
            return None
    now = time.time() if now is None else now
    percentages = []
    for key in ("primary", "secondary"):
        window = bucket.get(key)
        if not isinstance(window, dict):
            continue
        resets = window.get("resetsAt")
        percent = window.get("usedPercent")
        if type(resets) in (int, float) and resets <= now:
            continue
        if type(percent) is int and 0 <= percent <= 100:
            percentages.append(percent)
    allowance = bucket.get("ordinaryUsageAllowed")
    reason = bucket.get("rateLimitReachedType")
    credits = bucket.get("credits")
    usable_credits = isinstance(credits, dict) and (
        credits.get("hasCredits") is True or credits.get("unlimited") is True
    )
    if allowance is False or (allowance is None and isinstance(reason, str) and (
        reason in HARD_LIMITS or (reason == "rate_limit_reached" and not usable_credits)
    )):
        return UsageReading("exhausted")
    if percentages and max(percentages) >= WARNING_PERCENT:
        return UsageReading("near", 100 - max(percentages), usable_credits, available=allowance is True)
    if percentages or allowance is True:
        return UsageReading("ok", available=allowance is True)
    return None


def read_usage(executable, stop, *, timeout=12):
    deadline = time.monotonic() + timeout
    with subprocess.Popen(
        [str(executable), "app-server", "--listen", "stdio://"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as server:
        messages = SimpleQueue()

        def read_lines():
            try:
                for line in server.stdout:
                    messages.put(line)
            except (OSError, ValueError):
                pass
            finally:
                messages.put(None)

        threading.Thread(target=read_lines, daemon=True).start()

        def exchange(method, params, request_id=None):
            message = {"method": method}
            if params is not None:
                message["params"] = params
            if request_id is not None:
                message["id"] = request_id
            server.stdin.write(json.dumps(message) + "\n")
            server.stdin.flush()
            if request_id is None:
                return None
            while not stop.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    line = messages.get(timeout=min(remaining, 0.1))
                except Empty:
                    continue
                if line is None:
                    break
                try:
                    reply = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(reply, dict) and reply.get("id") == request_id:
                    return reply.get("result")
            return None

        try:
            if exchange("initialize", {"clientInfo": {
                "name": "deskbuddy", "title": "Desk Buddy", "version": "1",
            }}, 1) is None:
                return UsageProbe(False)
            exchange("initialized", None)
            result = exchange("account/rateLimits/read", None, 2)
            return UsageProbe(isinstance(result, dict), parse_usage(result))
        finally:
            server.stdin.close()
            try:
                server.wait(timeout=0.4)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


class UsageMonitor:
    def __init__(self):
        self.snapshot = UsageProbe()
        self.stop = threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while not self.stop.is_set():
            try:
                executable = codex_cli()
                self.snapshot = read_usage(executable, self.stop) if executable else UsageProbe()
            except (OSError, ValueError):
                self.snapshot = UsageProbe(False)
            self.stop.wait(RETRY_SECONDS if self.snapshot.reachable is False else POLL_SECONDS)

    def close(self):
        self.stop.set()
