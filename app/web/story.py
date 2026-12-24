"""What happened, what it affects and what to try, as sentences people would say."""
from __future__ import annotations

from app.web import text
from app.web.view import ProjectView

# Failures that mean nothing came back at all.
SILENT = {"web.refused", "web.timeout", "web.broken", "web.busy", "port.closed", "port.timeout", "ping.silent"}


def story(p: ProjectView, name: str = "") -> list[str]:
    """With a name it can stand alone. Without one it belongs below that name."""
    c = p.main
    if not c or p.status not in ("down", "degraded", "unknown"):
        return []
    state, end = c.state, "" if name else ".row"
    said = text.say(state.message, state.args)
    if p.status == "unknown":
        first = text.t(f"story.unknown{end}", name=name, when=text.ago(state.last_good)) if state.last_good else ""
        found = [first, said]
    elif state.message in SILENT and state.since:
        found = [text.t(f"story.silent{end}", name=name, when=text.ago(state.since))]
    else:
        found = [text.t(f"story.{p.status}{end}", name=name, when=text.ago(state.since)) if state.since else "", f"{c.label}: {said}"]
    if p.status != "unknown" and c.affects:
        found.append(c.affects if c.affects[-1] in ".!?…" else f"{c.affects}.")
    return [x for x in found if x]


def advice(p: ProjectView) -> str:
    c = p.main
    key = f"{c.state.message}.try" if c else ""
    return text.say(key, c.state.args) if c and p.status in ("down", "degraded", "unknown") and text.has(key) else ""
