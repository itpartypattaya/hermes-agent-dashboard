"""«Security and shield» — only what is measurable.

  • Tirith fail-open events over 7 days — grep of the logs for security.tirith_regex; 0 = the
    engine never failed open. Hermes itself has no scanner since 0.21.6: one is there only as a plugin.
  • Watchdog statuses (security/cron.watchdogs) — from cron/jobs.json.
  • Shield file — last git change date; Tirith flags from config.yaml.
  • Prompt-injection evals — number of scenarios in security.evals_path.
If a detector does not exist for something, the metric is not drawn at all —
never an eternal zero.
"""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timedelta

from . import gen_connectors
from .common import duration, esc, home, kpi, parse_ts, read_text_safe, recall, sec, tz, yaml_get
from .config import DEFAULTS, current
from .gen_cron import failed_status, job_problems, read_jobs
from .i18n import _, date_fmt, lang
from .skill_files import config_list


# The defaults up to v0.20.0. They stood in dashboard.example.json, and a copy of them is not the owner's own choice.
FORMER = {"tirith_regex": r"tirith\s+(?:path\s+resolved\s+to\s+None|spawn\s+failed|timed\s+out\s+after|returned\s+unexpected\s+exit\s+code)|tirith.*scanning\s+disabled",
          "log_files": ["logs/gateway.log", "logs/gateway.log.1", "logs/agent.log", "logs/agent.log.1", "logs/errors.log", "logs/errors.log.1"]}


def _setting(key: str):
    default = DEFAULTS["security"][key]
    value = current().get(f"security.{key}", default)
    return default if value == FORMER[key] else value


def scanner_configured() -> bool:
    """Whether there is a scanner that could fail: a plugin with tirith in its name that is switched on, the one an old Hermes had
    inside, or another that the owner has given words of its own in security.tirith_regex."""
    words = str(_setting("tirith_regex") or "")
    if words != DEFAULTS["security"]["tirith_regex"]:
        return bool(words)
    return _core_flag("tirith_enabled") in ("true", "yes", "on") or recall(("scanner",), _scanner_plugin)


def _core_flag(name: str) -> str:
    """A setting of the scanner Hermes had inside. The migration of config.yaml to version 50 took it away together with them:
    in a newer file it is a line somebody has carried over, and nothing reads it."""
    version = yaml_get("_config_version", "0")
    return yaml_get(f"security.{name}", "").lower() if version.isdecimal() and int(version) < 50 else ""


def _scanner_plugin() -> bool:
    """The two lists are read without a YAML library: a python without one must not take a plugin that is off for one that is on."""
    settings = read_text_safe(home() / "config.yaml")
    enabled, disabled = (set(config_list(settings, "plugins", key)) for key in ("enabled", "disabled"))
    plugins = gen_connectors._installed()
    return any("tirith" in f'{p["key"]} {p["name"]} {p["folder"].name}'.lower() and names & enabled and not names & disabled
               for p, names in zip(plugins, gen_connectors._identities(plugins)))


def tirith_failures_7d() -> tuple[int, float | None] | None:
    """(failures in 7 days, time of the last dated one); None: no detector, no logs to search, or a
    log that cannot be read while the others hold nothing: "0 · clean" would be a guess."""
    if not scanner_configured():
        return None
    rx = re.compile(str(_setting("tirith_regex")), re.IGNORECASE)
    cutoff = datetime.now() - timedelta(days=7)
    line_re = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
    failures, last, seen, unread = set(), None, False, False      # a warning is in agent.log and in errors.log, and the owner may have named both
    for name in _setting("log_files") or []:
        at = None               # a line without a date continues the record above it
        try:
            with (home() / name).open(encoding="utf-8", errors="ignore") as fh:
                seen = True
                for line in fh:
                    m = line_re.match(line)
                    if m:
                        try:
                            at = datetime.fromisoformat(m.group(1))      # strptime took most of the time
                        except ValueError:
                            pass
                    if not rx.search(line) or (at is not None and at < cutoff):
                        continue
                    if at is not None:
                        last = max(last or 0.0, at.timestamp())
                    failures.add((at, line.strip()))
        except FileNotFoundError:
            continue
        except OSError:
            unread = True
    n = len(failures)
    return (n, last) if n or (seen and not unread) else None


def watchdog_state(jid: str) -> tuple[str, str, str]:
    """(tile class, status, last tick) of one watchdog job."""
    jobs = read_jobs()
    if jobs is None:
        return "warn", "—", "—"
    j = next((x for x in jobs if x.get("id") == jid), None)
    if not j:
        return "warn", _("no job"), "—"
    if not j.get("enabled", True):
        return "no", _("disabled"), "—"
    ran = parse_ts(j.get("last_run_at"))
    tick = date_fmt(datetime.fromtimestamp(ran, tz()), "%d.%m %H:%M") if ran is not None else "—"
    problems, st = job_problems(j), str(j.get("last_status") or "")
    if "overdue" in problems:
        return "no", _("overdue by {t}").format(t=duration(problems["overdue"])), tick
    if "failed" in problems:
        return "no", failed_status(j), tick
    if "undelivered" in problems:       # a watchdog whose alarm reaches nobody does not watch
        return "warn" if problems["undelivered"] == "earlier" else "no", _("result not delivered"), tick
    if st == "cancelled":
        return "na", _("stopped on request"), tick
    return ("ok", "ok", tick) if st else ("warn", "—", tick)


def file_git_date(rel: str) -> str:
    try:
        out = subprocess.run(["git", "-C", str(home()), "log", "-1", "--format=%cs", "--", rel],
                             capture_output=True, text=True, timeout=10).stdout.strip()
        if out:
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    p = home() / rel
    return datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d") if p.is_file() else "—"


def evals_count(rel: str) -> int:
    try:
        d = json.loads((home() / rel).read_text(encoding="utf-8"))
        return len(d.get("evals", [])) if isinstance(d, dict) else len(d)
    except (OSError, ValueError, TypeError):
        return 0


def build() -> str:
    cfg = current()
    tiles = ""
    found = tirith_failures_7d()
    tf = found[0] if found else None
    chan = str(cfg.get("security.alert_channel_label", "") or "")
    if tf is not None:
        tiles += kpi("ok" if tf == 0 else "no", _("Tirith fail-open · 7d"),
                     (_("0 · clean") if tf == 0 else str(tf)),
                     _("command scanner failures") if tf == 0 else (_("engine failed open") + (f" — {chan}" if chan else "")))
    for w in cfg.get("cron.watchdogs", []):
        cls, st, tick = watchdog_state(str(w.get("id", "")))
        tiles += kpi(cls, cfg.text(w.get("label", ""), lang()), esc(st),
                     f"{cfg.text(w.get('schedule', ''), lang())} · {_('tick')} {tick}")

    cards = ""
    shield = str(cfg.get("security.shield_file", "") or "")
    en, fo = _core_flag("tirith_enabled"), _core_flag("tirith_fail_open")
    bullets = cfg.list_text(cfg.get("security.shield_bullets", {}), lang())
    if shield or bullets or en:
        lis = "".join(f"<li>{b}</li>" for b in bullets)
        if en:
            state = {"true": _("on"), "yes": _("on"), "on": _("on"), "false": _("off"), "no": _("off"), "off": _("off")}.get(en, en)
            fo_note = (_("fail-open: when Tirith fails, commands are not blocked — that is why a watchdog watches the engine")
                       if fo in ("true", "yes", "on") else _("fail-closed: a Tirith failure blocks commands"))
            lis += f"<li>{_('Tirith command scanner')}: <b>{esc(state)}</b> · {esc(fo_note)}</li>"
        pill = (f'<span class="pill p-ok">{_("updated")} {esc(file_git_date(shield))}</span>' if shield else "")
        cards += (f'<div class="card"><div class="uhead"><h3>{_("Shield — rules of the agent")}</h3>{pill}</div>'
                  f'<ul class="own">{lis}</ul></div>')
    evals = str(cfg.get("security.evals_path", "") or "")
    ebul = cfg.list_text(cfg.get("security.evals_bullets", {}), lang())
    if evals:
        n = evals_count(evals)
        cards += (f'<div class="card"><div class="uhead"><h3>{_("Prompt-injection evals")}</h3>'
                  f'<span class="pill p-avail">{n} {_("scenarios")}</span></div><ul class="own">'
                  + "".join(f"<li>{b}</li>" for b in ebul) + '</ul></div>')

    if not tiles and not cards:
        return ""
    body = (f'<div class="kpis">{tiles}</div>' if tiles else "") + \
           (f'<div class="grid us2" style="margin-top:15px">{cards}</div>' if cards else "")
    return sec(_("Security and shield"), _("watchdogs · logs 7d · rules · evals"), body, sec_id="security")
