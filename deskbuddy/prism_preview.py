"""Clock placement and footer layout in the prism's logical 240 × 240 pixels."""

from .prism import CONNECTION_STATES, LOW_USAGE_STATES, RECOVERY_STATES, USAGE_STATES

ORDINARY = {"IDLE", "CODEX WORKING", "CLAUDE WORKING", "WORKING TEST", "TIMER RUNNING",
            "COMFYUI WORKING", "COMFYUI QUEUED"} | LOW_USAGE_STATES


def screen_mode(state, placement, symbol, idle_due, sleep, idle_graph="", default_graph=""):
    if idle_due and sleep:
        return "blank"
    if idle_due and idle_graph:
        return "idle_graph"
    if default_graph and state in ORDINARY and not idle_due:
        return "default_graph"
    if placement == "main" and state in ORDINARY:
        return "main"
    if idle_due:
        return "clock"
    if placement == "overlay" and symbol and state in ORDINARY:
        return "overlay"
    return "status"


def draw_footer(canvas, snapshot, mode, *, offline=False, queued=0):
    state, phase, seconds, fraction, count, _ = snapshot
    u = canvas.unit

    def text(x, y, value, anchor, color, height):
        canvas.create_text(u(x), u(y), text=value, anchor=anchor, fill=color,
                           font=("Consolas", -max(1, u(height))), tags="prism_footer")

    if mode == "main":
        canvas.create_rectangle(0, u(224), u(240), u(240), fill="black", outline="")
        if not offline:
            text(5, 232, state, "w", "white", 9)
        right = [f"Q {'99+' if queued >= 100 else queued}"] if queued else []
        if phase != "N":
            right.append(f"{seconds//60}:{seconds%60:02}")
        if right:
            text(235, 232, "  ".join(right), "e", "white", 15)
        return
    orange = (state.startswith(("INPUT ", "NAME ", "CALENDAR ")) or state in CONNECTION_STATES
              or state in USAGE_STATES - RECOVERY_STATES)
    color = "#ffa500" if orange else "#00ffff"
    canvas.create_rectangle(0, u(208), u(240), u(240), fill="black", outline="")
    if count:
        text(16, 215, state, "w", color, 9)
        count_text = "99+ ALERTS" if count >= 100 else "1 ALERT" if count == 1 else f"{count} ALERTS"
        text(224, 215, count_text, "e", "white", 15)
    else:
        large = state in USAGE_STATES or state in CONNECTION_STATES
        text(120, 215 if large else 213, state, "center", color, 15 if large else 9)
    if phase != "N" and state != "OFFLINE":
        hours, rem = divmod(seconds, 3600)
        minutes, sec = divmod(rem, 60)
        value = (f"{hours}:{minutes:02}:{sec:02}" if hours else f"{minutes:02}:{sec:02}")
        prefix = "PAUSED " if phase.startswith("P") else "DONE " if phase == "F" else ""
        text(120, 229 if count else 225, prefix + value, "center", color, 15)
        canvas.create_rectangle(u(20), u(237), u(220), u(240), fill="#808080", outline="")
        if fraction >= 5:
            canvas.create_rectangle(u(20), u(237), u(20 + fraction//5), u(240), fill=color, outline="")
