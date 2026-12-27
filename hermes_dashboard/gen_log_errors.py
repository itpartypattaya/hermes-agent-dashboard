"""«Errors in the log» card — which part of Hermes breaks, and on how many days.

The source is logs/errors.log with its two older files. The text of an error holds paths, addresses and what people wrote, so
nothing of a line leaves this module but its time and one name of a closed list. The name of the module that wrote it is not
shown either: a line inside a traceback can look like a record, and then its own text would stand there.
"""
from __future__ import annotations

import time
from collections import Counter
from datetime import datetime, timedelta
from datetime import time as clock

from .common import esc, home, log_records, tz
from .gen_connectors import CHANNELS, LEFT_CHANNELS, channel_name
from .i18n import _, date_fmt, pl
from .strip import day_strip

FILES = ("errors.log.2", "errors.log.1", "errors.log")       # hermes_logging.py keeps no more
WINDOW_DAYS = 14            # as in the card of the tools above it
# After COMPONENT_PREFIXES in hermes_logging.py, by the first word of a module only; the libraries are the ones the channels and the models talk through.
PARTS = (("telegram", ("telegram", "telethon")), ("discord", ("discord",)), ("slack", ("slack_bolt", "slack_sdk")),
         ("tools", ("tools", "browser", "speech", "approval", "bots", "terminal_backends")), ("cron", ("cron",)),
         ("agent", ("agent", "run_agent", "model_tools", "batch_runner", "openai", "anthropic", "httpx")), ("gateway", ("gateway",)),
         ("plugins", ("hermes_plugins", "plugins")), ("app", ("hermes_cli", "cli", "tui_gateway", "uvicorn")))
CHANNEL_MODULES = ("hermes_plugins.platforms__", "plugins.platforms.", "gateway.platforms.")


def part_of(module: str) -> str:
    """The key of PARTS, the name of a channel Hermes comes with, or "other"."""
    for prefix in CHANNEL_MODULES:
        name = module[len(prefix):].split(".")[0] if module.startswith(prefix) else ""
        if name in CHANNELS or name in LEFT_CHANNELS:       # a word of somebody's own plugin is not printed
            return name
    top = module.split(".")[0]
    return next((part for part, tops in PARTS if top in tops), "other")


def label(part: str) -> str:
    return {"tools": _("Tools"), "cron": "Cron", "agent": _("Agent and models"), "gateway": _("Gateway"), "plugins": _("Plugins"),
            "app": _("App and commands"), "other": _("Other")}.get(part) or channel_name(part)


def collect(now: float | None = None) -> dict | None:
    """{"since": when the log begins if that is inside the window, "rows": [{"part", "count", "days", "by_day", "last"}]}; None = there is no log to read."""
    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now, tz()).date()
    dates = [today - timedelta(days=back) for back in range(WINDOW_DAYS - 1, -1, -1)]
    start, first, found = datetime.combine(dates[0], clock(), tz()).timestamp(), None, {}
    sizes = []
    for name in FILES:
        try:
            path = home() / "logs" / name
            sizes.append(path.stat().st_size)
            for at, level, module in log_records(path):
                first = at if first is None else min(first, at)     # of any level: the log reaches back to its first warning
                if start <= at <= now and level in ("ERROR", "CRITICAL"):
                    found.setdefault(part_of(module), []).append(at)
        except FileNotFoundError:       # not there, or moved on to the next name a moment ago
            continue
    if not sizes or any(sizes) and first is None:       # no file, or not one line of them is a record: that is not "no errors"
        return None
    since = first if first is not None and first > start else None  # an empty log is a new one or a calm one
    begins = datetime.fromtimestamp(since or start, tz()).date()
    out = []
    for part, times in found.items():
        on = Counter(datetime.fromtimestamp(t, tz()).date() for t in times)
        out.append({"part": part, "count": len(times), "days": len(on), "by_day": [(day, on[day] if day >= begins else None) for day in dates], "last": max(times)})
    return {"since": since, "rows": sorted(out, key=lambda r: (-r["count"], -r["last"], r["part"]))}


def card(data: dict | None) -> str:
    head = f'<div class="card full" id="logerrors"><div class="uhead"><h3>{esc(_("Errors in the log"))}</h3>'
    if data is None:
        return (head + f'<span class="pill p-part">{esc(_("no data"))}</span></div><div class="algo">'
                + esc(_("logs/errors.log of Hermes is missing or cannot be read.")) + '</div></div>')
    if data["rows"]:
        body = ""
        for r in data["rows"]:
            on = pl(r["days"], _("on {n} day|on {n} days"))
            strip = day_strip([None if n is None else {"n": n, "bad": n, "title": f"{date_fmt(day)}: {n}"} for day, n in r["by_day"]], on)
            body += (f'<tr><td>{esc(label(r["part"]))}</td><td><b>{r["count"]}</b></td>'
                     f'<td class="muted">{date_fmt(datetime.fromtimestamp(r["last"], tz()), "%d.%m %H:%M")}</td>'
                     f'<td style="white-space:nowrap">{strip} <span class="pill p-avail">{esc(on)}</span></td></tr>')
        body = (f'<div class="tw"><table class="jtab"><tr><th>{esc(_("Part of Hermes"))}</th><th>{esc(_("Times"))}</th><th>{esc(_("Last seen"))}</th>'
                f'<th>{esc(_("By day"))}</th></tr>{body}</table></div>')
    else:
        body = f'<div class="algo">{esc(_("Hermes has written down no errors in this time."))}</div>'
    period = f'{_("since")} {date_fmt(datetime.fromtimestamp(data["since"], tz()))}' if data["since"] else _("14 days")
    return (head + f'<span class="pill p-avail">{esc(period)}</span></div>{body}<div class="algo" style="margin-top:12px">'
            + esc(_("What Hermes itself writes into its log as an error; warnings are not counted. A single column is a one-time outburst, a row of columns is something that keeps breaking. The texts are not shown on purpose: they can hold addresses and private data. They are in logs/errors.log."))
            + '</div></div>')
