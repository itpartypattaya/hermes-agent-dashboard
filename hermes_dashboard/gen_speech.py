"""«Speech recognition»: the model that turns speech into text, the ones that take over, and who did it last.

Shown where dashboard.json asks for it, `speech.chains`. A chain with "from": "stt" is what Hermes uses now: stt.provider, and the list
stt.<provider>.chain where that provider is a plugin that walks one. A chain with "steps" is written by hand, for a script or a skill
that has its order in its own code; the card says so, for nothing keeps it up to date.

Who answered is read from logs/agent.log by the `log_regex` of the chain. Of a line only the names of the links, the time and one word
for the reason leave this module: the text may quote what a provider said.
"""
from __future__ import annotations

import re
from datetime import datetime

from . import provider_log
from .common import _RECORD, esc, home, parse_ts, recall, tz
from .config import Config, speech_chain_error
from .gen_connectors import PROV_NAME, _flag, _section, _short_model, _word, load_yaml_config
from .i18n import _, date_fmt

LOGS = ("logs/agent.log.3", "logs/agent.log.2", "logs/agent.log.1", "logs/agent.log")     # hermes_logging.py keeps no more


# ── what is known ─────────────────────────────────────────────────────

def _step(link: dict, about: dict) -> dict:
    given = link.get("name")
    name = _word(given if isinstance(given, str) else "")       # a dictionary = the words of the owner, one for each language
    more = about.get(name) if isinstance(about.get(name), dict) else {}
    files = more.get("files") or []
    return {"id": name, "name": PROV_NAME.get(name, name) or given, "model": _short_model(link.get("model")), "role": link.get("role"),
            "note": link.get("note") or more.get("note"), "missing": not all((home() / str(f)).is_file() for f in files)}


def _in_use(about: dict) -> tuple[list[dict], str]:
    """(the links Hermes uses now, "" | "unreadable" | "off" | "auto")."""
    y = recall(("speech-config",), load_yaml_config)
    if y is None:
        return [], "unreadable"
    stt = _section(y, "stt")
    if not _flag(stt.get("enabled"), True):
        return [], "off"
    provider = str(stt.get("provider") or "")
    if provider in ("", "auto"):
        return [], "auto"
    own = _section(stt, provider)
    if isinstance(own.get("chain"), list):
        links = [link for link in own["chain"] if isinstance(link, dict) and link.get("name")]
    else:
        links = [{"name": provider, "model": own.get("model") or own.get("model_id")}]
    return [_step(link, about) for link in links], ""


def _read_log(pattern: str, names: list[str]) -> dict | None:
    """{"since", "count": {name: answers}, "refused": {name: (when, why)}, "last": (name, when), "nobody": times}; None = there is no log
    to read. "refused" is only who has not answered since. What came later is told by the order of the lines: several fit into a second."""
    rx, since = re.compile(pattern), None
    out: dict = {"count": dict.fromkeys(names, 0), "refused": {}, "last": None, "nobody": 0}
    for name in LOGS:
        try:
            with (home() / name).open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    record = _RECORD.match(line)
                    if not record:
                        continue
                    since = since or parse_ts(record.group(1))
                    said = rx.match(line[record.end():].rstrip("\n"))       # from its first word: a message of a chat may quote the rest
                    if not said:
                        continue
                    at, who = parse_ts(record.group(1)) or 0, said["who"]
                    if not who:
                        out["nobody"] += 1
                    elif who in out["count"]:
                        out["count"][who] += 1
                        out["last"] = (who, at)
                        out["refused"].pop(who, None)
                    refused = (said["refused"] if "refused" in rx.groupindex else "") or ""
                    for n in names:
                        why = re.search(rf"(?:^|; ){re.escape(n)}: ([^;]*)", refused)
                        if why:
                            out["refused"][n] = (at, provider_log.why(why[1]))
        except OSError:         # not there, or moved on to the next name a moment ago
            continue
    return {**out, "since": since} if since else None


def collect(cfg: Config) -> list[dict]:
    """The chains without a word of HTML, each {"title", "note", "steps", "state", "live", "log"}."""
    chains = []
    for said in cfg.get("speech.chains", []):
        if speech_chain_error(said):        # validate() has named it
            continue
        about = said.get("about") or {}
        live = said.get("from") == "stt"
        steps, state = _in_use(about) if live else ([_step(s, about) for s in said["steps"]], "")
        names, pattern = [s["id"] for s in steps], said.get("log_regex")
        log = recall(("speech-log", pattern, *names), lambda: _read_log(pattern, names)) if pattern and steps else None
        chains.append({"title": said.get("title"), "note": said.get("note"), "steps": steps, "state": state, "live": live,
                       "log": log, "asked": bool(pattern and steps)})
    return chains


# ── what the reader sees ──────────────────────────────────────────────

def _time(at: float) -> str:
    return date_fmt(datetime.fromtimestamp(at, tz()), "%d.%m %H:%M")


def _row(cfg: Config, lang: str, i: int, step: dict, log: dict | None) -> str:
    last = log["last"] if log else None
    refused = log["refused"].get(step["id"]) if log else None
    cls, pip, notes = "lnk", "pip off", [esc(cfg.text(step["note"], lang))] if step["note"] else []
    if last and last[0] == step["id"] and not refused:
        cls, pip = "lnk act", "pip on"
        notes.append(f'<b>{_("answered last")}</b> {esc(_time(last[1]))}')
    elif refused:
        pip = "pip warn"
        why = {"money": _("no money or credits, or a spending limit is reached"), "limit": _("too many requests or the quota is used up"),
               "key": _("the key was not accepted")}.get(refused[1])
        notes.append(f'<b>{esc(_("refused {t}").format(t=_time(refused[0])))}</b>' + (f": {esc(why)}" if why else ""))
    if step["missing"]:
        cls, pip = "lnk", "pip bad"
        notes.append(f'<b>{_("the files of the model are missing")}</b>')
    rank = cfg.text(step["role"], lang) or (_("reserve {n}").format(n=i) if i else _("goes first"))
    name = f'{cfg.text(step["name"], lang)} {step["model"]}'.strip()
    seen = log and (last or log["nobody"])
    count = f'<span class="v">{log["count"][step["id"]]}</span><small>{esc(_("recognised"))}</small>' if seen else ""
    return (f'<div class="{cls}"><span class="{pip}"></span><div class="w"><div class="r">{esc(rank)}</div><div class="n">{esc(name)}</div>'
            f'<div class="d">{" · ".join(notes)}</div></div><div class="c">{count}</div></div>')


def _foot(chain: dict) -> list[str]:
    said = []
    if chain["state"]:
        said.append({"unreadable": _("config.yaml could not be read"), "off": _("Speech recognition is switched off in config.yaml."),
                     "auto": _("Nothing is chosen, so Hermes takes Nous when you are signed in there, else Whisper on this machine.")}[chain["state"]])
    elif len(chain["steps"]) == 1:
        said.append(_("There is no reserve: when this model fails, the speech stays without a text."))
    elif not chain["steps"]:
        said.append(_("The chain in config.yaml is empty."))
    log = chain["log"]
    if log:
        since = date_fmt(datetime.fromtimestamp(log["since"], tz()))
        if not (log["last"] or log["nobody"]):
            said.append(_("In the log nothing was recognised since {d}: which model answers is not known.").format(d=since))
        else:
            said.append(_("Counted from the log, since {d}.").format(d=since)
                        + (" " + _("Not recognised by any model: {n}.").format(n=log["nobody"]) if log["nobody"] else ""))
    elif chain["asked"]:
        said.append(_("Who answers is not known: the log could not be read."))
    if not chain["live"]:
        said.append(_("The order is written in the settings of the dashboard, not read from the agent."))
    return said


def section(cfg: Config, chains: list[dict], lang: str) -> str:
    if not chains:
        return ""
    cards = ""
    for chain in chains:
        note = cfg.text(chain["note"], lang)
        rows = "".join(_row(cfg, lang, i, step, chain["log"]) for i, step in enumerate(chain["steps"]))
        cards += (f'<div class="card"><h3>{esc(cfg.text(chain["title"], lang))}</h3>' + (f'<p class="own">{esc(note)}</p>' if note else "")
                  + (f'<div class="chainv">{rows}</div>' if rows else "") + f'<div class="algo">{esc(" ".join(_foot(chain)))}</div></div>')
    return (f'<div class="sec"><div class="sec-h"><h2>{_("Speech recognition")}</h2><span class="ln"></span>'
            f'<span class="note">{_("who turns speech into text · on failure — the next one")}</span></div><div class="grid g2">{cards}</div></div>')
