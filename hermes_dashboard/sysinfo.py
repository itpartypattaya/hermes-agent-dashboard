"""Host facts for the Overview: gateway status, uptime, load, disk, RAM, git,
crontab, autosync log. Everything degrades to "—" — a missing tool never
breaks the page.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .common import home, read_text_safe, tz
from .config import current
from .i18n import _, number
from .whose import other_agent


def _run(cmd: list[str], timeout: int = 10) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def git(*args: str) -> str:
    """What git says about the home of the agent, "" if nothing. The settings of a repository name programs git starts, so
    one of another user is left alone."""
    return "" if other_agent(current()) else _run(["git", "-C", str(home()), *args]).strip()


def gateway_state() -> str:
    if current().data:
        return os.environ.get("HERMES_DASHBOARD_GATEWAY") or "unknown"      # inside Hermes: who asked for the build knows
    unit = str(current().get("paths.gateway_unit") or "hermes-gateway")
    out = _run(["systemctl", "is-active", "--", unit]).strip()
    return out or "unknown"


JUST_STOPPED_S = 180            # a little over gen_channels.STALE_S: by then the file of a gateway that was stopped has grown old


def gateway_just_stopped() -> bool:
    """False for a unit that never ran here or that systemd does not know."""
    unit = str(current().get("paths.gateway_unit") or "hermes-gateway")
    at = _run(["systemctl", "show", "--property=InactiveEnterTimestampMonotonic", "--", unit]).strip().rpartition("=")[2]
    return at.isdecimal() and int(at) > 0 and time.monotonic() - int(at) / 1e6 < JUST_STOPPED_S


def gateway_look(state: str) -> tuple[str, str]:
    """(tile class, dot colour). A host without systemd says nothing about the gateway: neutral."""
    if state == "active":
        return "ok", "var(--ok)"
    if state in ("", "unknown"):
        return "na", "var(--ink3)"
    if state in ("activating", "reloading"):
        return "warn", "var(--part)"
    return "no", "var(--no)"


def state_label(state: str) -> str:
    """The systemd word in the reader's language."""
    return {"": _("unknown"), "unknown": _("unknown"), "failed": _("crashed"), "inactive": _("stopped"),
            "activating": _("starting"), "deactivating": _("stopping"), "reloading": _("reloading")}.get(state, state)


def uptime_text() -> str:
    """'5 w 2 d' style, from /proc/uptime (locale-independent, translated)."""
    try:
        secs = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return "—"
    d, rem = divmod(int(secs), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    w, d = divmod(d, 7)
    parts = []
    if w:
        parts.append(f"{w} {_('w')}")
    if d:
        parts.append(f"{d} {_('d')}")
    if not w and h:
        parts.append(f"{h} {_('h')}")
    if not w and not d and m:
        parts.append(f"{m} {_('min')}")
    return " ".join(parts) or f"0 {_('min')}"


def loadavg() -> str:
    try:
        return " ".join(Path("/proc/loadavg").read_text().split()[:3])
    except (OSError, IndexError):
        return "—"


def cores() -> str:
    return str(os.cpu_count() or "?")


def disk() -> tuple[str, float | None]:
    """The disk the agent lives on, and how full it is for the agent.

    The share is the one `df` prints: used / (used + available). Blocks reserved for
    root are neither, and counting them as free shows 78% on a disk df calls 82% full.
    """
    try:
        u = shutil.disk_usage(home())
    except OSError:
        return "—", None
    gb = 1024 ** 3
    return _("{free} GB\nfree of {total}").format(free=f"{u.free/gb:.0f}", total=f"{u.total/gb:.0f}"), (u.used * 100 / (u.used + u.free) if u.used + u.free else None)


def ram() -> tuple[str, float | None]:
    try:
        info = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _s, v = line.partition(":")
            info[k] = int(v.split()[0])
        total = info["MemTotal"] / 1024 / 1024
        free = info.get("MemAvailable", 0) / 1024 / 1024
        return (_("{free} GB\nfree of {total}").format(free=number(f"{free:.1f}"), total=number(f"{total:.1f}")),
                (total - free) * 100 / total)
    except (OSError, KeyError, ValueError, IndexError, ZeroDivisionError):
        return "—", None


def git_head() -> tuple[str, str]:
    """(short sha, 'sha · subject' cut to 50 chars) of the config repo."""
    sha, subj = git("log", "-1", "--format=%h"), git("log", "-1", "--format=%h · %s")
    return sha or "—", (subj[:50] if subj else "—")


SYSTEM_CRONTAB, CRON_D = Path("/etc/crontab"), Path("/etc/cron.d")
SHORT = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *"}
_JOB = re.compile(r"(@\w+|(?:[\d*][^\s=]*\s+){2}(?:\S+\s+){2}\S+)\s+(.+)")        # not `MAILTO=…`: a schedule begins with a number or a star


def crontab_lines() -> list[str]:
    """The jobs of the crontab of this user and of the system, each as `minute hour day month weekday command`."""
    if current().data:
        return []               # inside Hermes nothing here depends on the crontab, and it is not ours to read
    try:                        # the cron of Debian passes over names with a dot: copies, and what a package manager has put aside
        files = [SYSTEM_CRONTAB] + sorted(p for p in CRON_D.iterdir() if re.fullmatch(r"[\w-]+", p.name, re.ASCII))
    except OSError:
        files = [SYSTEM_CRONTAB]
    own = current().crontab
    if own is None:
        own = _run(["crontab", "-l"])
    out = []
    for text, names_user in [(own, False)] + [(read_text_safe(p), True) for p in files]:
        for m in filter(None, map(_JOB.fullmatch, map(str.strip, text.splitlines()))):
            when, command = SHORT.get(m[1], m[1]), m[2]
            if names_user:      # in the files of the system the user stands before the command
                command = "".join(command.split(None, 1)[1:])
            if command and not when.startswith("@"):        # @reboot has no hour
                out.append(f"{when} {command.strip()}")
    return out


def cron_hhmm(substr: str) -> str:
    """HH:MM of the first crontab line whose command contains substr, else '—'."""
    for line in crontab_lines():
        parts = line.split(None, 5)
        if len(parts) < 6 or substr not in parts[5]:
            continue
        mn, hr = parts[0], parts[1]
        if re.fullmatch(r"\d{1,2}", mn) and re.fullmatch(r"\d{1,2}", hr):
            return f"{int(hr):02d}:{int(mn):02d}"
    return "—"


def cron_every_minutes(*names: str) -> int | None:
    """Minutes between two runs of a job that works round the clock, the longest where they differ. None: no such job, or it rests at night
    or on some days, and then "every N minutes" is not true. The job is known by the first of the names any command has: when that one
    rests, another job with a later name does not speak for it."""
    jobs = [line.split(None, 5) for line in crontab_lines()]
    for parts in next(filter(None, ([j for j in jobs if len(j) == 6 and name in j[5]] for name in names)), []):
        if parts[1:5] != ["*"] * 4:
            continue
        minutes = set()
        for part in parts[0].split(","):
            m = re.fullmatch(r"(\d+)|(?:\*|(\d+)-(\d+))(?:/(\d+))?", part)       # a step only after a star or a range, or cron refuses the line
            if not m or m[4] and not int(m[4]):
                break
            first, last = (int(m[1]), int(m[1])) if m[1] else (int(m[2] or 0), int(m[3] or 59))
            if not first <= last <= 59:
                break
            minutes.update(range(first, last + 1, int(m[4] or 1)))
        else:
            if minutes:
                at = sorted(minutes)
                return max(b - a for a, b in zip(at, at[1:] + [at[0] + 60]))
    return None


def last_sync() -> str:
    """Time of the last autosync run in the dashboard timezone, from git-autosync.log."""
    log = home() / "git-autosync.log"
    if not log.is_file():
        return _("no data")
    ts = None
    rx = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)Z")
    try:
        with log.open(encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if re.search(r"push: ok|commit:|memory:|PR", line):
                    m = rx.match(line)
                    if m:
                        ts = m.group(1)
    except OSError:
        return _("no data")
    if not ts:
        return _("no data")
    try:
        d = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        return d.astimezone(tz()).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return ts


def now_label() -> str:
    n = datetime.now(timezone.utc)
    return f"{n.strftime('%Y-%m-%d %H:%M')} UTC · {n.astimezone(tz()).strftime('%H:%M')} {current().get('timezone.label','')}"
