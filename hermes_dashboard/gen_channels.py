"""Whether the agent is reachable: what the running gateway says about each of its channels.

The source is gateway_state.json, which Hermes keeps for its own status pages (gateway/status.py) and stamps anew
every minute. The reasons it writes there are free text, with addresses and names in it: only the name of a channel,
one of four states and the time an outage began leave this module.
"""
from __future__ import annotations

import json
import time

from . import sysinfo
from .common import home, parse_ts
from .gen_connectors import channel_name
from .i18n import _, pl

FILE = "gateway_state.json"
DRIFT = 200                 # gateway/status.py, START_TIME_DRIFT_TOLERANCE: macOS tells the start of one process a second or two apart
STALE_S = 120               # gateway/status.py, _RUNTIME_STATUS_STALE_TTL_S: a file older than that has no living writer
ALIVE = ("running", "degraded")     # degraded = no channel has connected yet; a watchdog that ends the process writes it with a reason
OK, UNSURE, DOWN, PAUSED = "ok", "unsure", "down", "paused"


def collect(now: float | None = None):
    """[{"name", "state", "since"}] of the channels that are switched on; () = no gateway keeps such a file here: an old Hermes, or a
    profile another gateway serves, where the file of the time before may lie; None = the file is there and says nothing one can trust."""
    now = time.time() if now is None else now
    try:
        doc = json.loads((home() / FILE).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return ()
    except (OSError, ValueError):
        return None
    if isinstance(doc, dict) and doc.get("gateway_state") in ("stopped", "startup_failed"):
        return ()
    if not isinstance(doc, dict) or doc.get("gateway_state") not in ALIVE or doc.get("exit_reason") or now - (parse_ts(doc.get("updated_at")) or 0) > STALE_S:
        return None
    channels = doc.get("platforms", {})
    if not isinstance(channels, dict) or not all(isinstance(c, dict) for c in channels.values()):
        return None
    out = []
    for name, c in sorted(channels.items()):
        # "work:telegram" belongs to another profile; a row of an earlier run stays in the file until the channel reports again
        if ":" in name or c.get("state") == "disabled" or _of_another_run(c, doc):
            continue
        # the state first: the flag stays behind when the owner pauses a channel or switches it off
        state = {"connected": OK, "paused": PAUSED, "fatal": DOWN}.get(str(c.get("state"))) or (DOWN if c.get("needs_attention") is True else UNSURE)
        out.append({"name": channel_name(name), "state": state, "since": parse_ts(c.get("retrying_since")) if state == DOWN else None})
    return out


def gateway(said: str, channels) -> str:
    """The state of the gateway: `said` by systemd, `channels` from collect(). To systemd a unit it has never heard of is as "inactive" as one
    that was stopped, and a gateway in Docker, under a user manager or in a terminal has none here. Its own fresh file knows better,
    but not that of a unit stopped a moment ago: Hermes ended by a signal leaves "running" in it (gateway/run_shutdown.py), and it looks alive
    for two minutes. For the same reason the other words of systemd stand."""
    alive = said in ("", "unknown", "inactive") and isinstance(channels, list)
    return "active" if alive and not (said == "inactive" and sysinfo.gateway_just_stopped()) else said


def _of_another_run(channel: dict, doc: dict) -> bool:
    """Where the system does not tell when a process began, Hermes writes null, and only the number is left to compare."""
    pid, began, its = channel.get("writer_pid"), channel.get("writer_start_time"), doc.get("start_time")
    return pid not in (None, doc.get("pid")) or isinstance(began, int) and isinstance(its, int) and abs(began - its) > DRIFT


def down(channels) -> list[dict]:
    return [c for c in channels or () if c["state"] == DOWN]


def look(channels) -> str:
    """The class of the tile: as bad as the worst channel. "" when none is in trouble."""
    states = {c["state"] for c in channels or ()}
    return "no" if DOWN in states else "warn" if UNSURE in states else ""


def fine(channels) -> bool:
    return not look(channels) and any(c["state"] == OK for c in channels or ())


def unsure(channels) -> str:
    """For the line of what could not be checked: a yellow tile above "nothing needs you" would be two answers."""
    names = [c["name"] for c in channels or () if c["state"] == UNSURE]
    return f'{_("connection not confirmed")}: {", ".join(names)}' if names else ""


def words(channels) -> str:
    """For the tile of the gateway: how many are connected, and the others by name. "" when there is nothing to say."""
    by = {state: [c["name"] for c in channels or () if c["state"] == state] for state in (OK, DOWN, UNSURE, PAUSED)}
    said = [pl(len(by[OK]), _("{n} channel connected|{n} channels connected"))] if by[OK] else []
    return " · ".join(said + [f"{label}: {', '.join(by[state])}" for state, label in (
        (DOWN, _("not connected")), (UNSURE, _("connection not confirmed")), (PAUSED, _("paused"))) if by[state]])
