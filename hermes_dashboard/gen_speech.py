"""«Speech recognition»: the model that turns speech into text, the ones that take over, and who did it last.

One card stands there without any setting: what Hermes uses for voice messages now. That is stt.provider with Whisper on the same machine
behind it (gateway/run_inbound_transcription.py tries it when the service has failed), or the list stt.<provider>.chain where the provider
is a plugin that walks one. Who does not speak to the agent does not see the card. `speech.chains` of dashboard.json puts others beside it:
"from": "stt" is the same live card, "steps" an order written by hand, for a script or a skill that has it in its own code; the card says
so, for nothing keeps it up to date.

Who answered is read from logs/agent.log, by the words of the core or by the `log_regex` of the chain. Of a line only the names of the
links, the time and one word for the reason leave this module: the text may quote what a provider said.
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
_LAST, _TAKEN, _HERE = object(), object(), object()       # what this module says by itself, see _words()
# speech/transcription/settings.py, BUILTIN_STT_LABELS: who writes a line into the log, and how a failure names it. A plugin does not
CORE = {"local": "Local Whisper", "local_command": "Local command", "groq": "Groq", "openai": "OpenAI", "mistral": "Mistral Voxtral", "xai": "xAI",
        "elevenlabs": "ElevenLabs Scribe", "deepinfra": "DeepInfra", "gemini": "Google Gemini"}
NAMES = {**PROV_NAME, "mistral": "Mistral", "xai": "xAI", "elevenlabs": "ElevenLabs", "deepinfra": "DeepInfra"}
# speech/transcription/*.py: how the core calls them in "Transcribed <file> via <words> (", where it is not by the id
IN_LOG = {"groq api": "groq", "mistral api": "mistral", "xai grok stt": "xai", "elevenlabs scribe": "elevenlabs", "local whisper": "local",
          "local stt command": "local", "local_command": "local"}
ANSWERED = re.compile(r"Transcribed .* via (?:command STT provider '([^']*)'|([\w .-]+?)) \(")
RECOVERED = "Configured STT failed for "            # gateway/run_inbound_transcription.py: and Whisper on this machine did it
NOBODY = "Voice transcription failed for "
FAILED = re.compile(r".*?: ([\w ]+) STT error \(HTTP ")         # cloud.py: the only failure that says whose it is


# ── what is known ─────────────────────────────────────────────────────

def _step(link: dict, about: dict) -> dict:
    given = link.get("name")
    name = _word(given if isinstance(given, str) else "")       # a dictionary = the words of the owner, one for each language
    more = about.get(name) if isinstance(about.get(name), dict) else {}
    files = more.get("files") or []
    return {"id": name, "name": NAMES.get(name, name) or given, "model": _short_model(link.get("model")), "role": link.get("role"),
            "note": link.get("note") or more.get("note"), "missing": not all((home() / str(f)).is_file() for f in files)}


def _in_use(cfg: Config, about: dict) -> tuple[list[dict], str, bool]:
    """(the links Hermes uses now, "" | "unreadable" | "off" | "auto", whether the core itself writes down who answered)."""
    y = recall(("speech-config",), load_yaml_config)
    if y is None:
        return [], "unreadable", False
    stt, known = _section(y, "stt"), _section(cfg.defaults or {}, "stt")
    if not _flag(stt.get("enabled"), True):
        return [], "off", False
    provider = str(stt.get("provider") or "").strip().lower()
    if provider in ("", "auto"):
        return [], "auto", True
    own = _section(stt, "providers", provider) or _section(stt, provider)
    if isinstance(own.get("chain"), list):
        return [_step(link, about) for link in own["chain"] if isinstance(link, dict) and link.get("name")], "", False

    def link(name: str, **more) -> dict:
        return {"name": name, "model": _section(stt, name).get("model") or own.get("model") or own.get("model_id") if name == provider
                else _section(stt, name).get("model"), **more}

    links = [link(provider)]
    if provider not in ("local", "local_command"):
        links.append(link("local", note=_LAST))
    steps = [_step(x, about) for x in links]
    for step in steps:
        if step["id"] in ("local", "local_command"):
            step.update(id="local", name=_HERE)
        step["model"] = step["model"] or _short_model(_section(known, step["id"]).get("model"))
    if provider == "nous":              # it is the service of OpenAI behind an account of Nous, and the log calls it so
        steps[0]["id"] = "openai"
    return steps, "", provider in (*CORE, "nous") or own.get("type") == "command" or bool(own.get("command"))


def _by_owner(rx, names: list[str]):
    """The pattern of the owner: (who answered or "", who refused and why) of a line, None = it speaks of something else."""
    def read(said: str):
        m = rx.match(said)          # from its first word: a message of a chat may quote the rest
        if not m:
            return None
        refused = (m["refused"] if "refused" in rx.groupindex else "") or ""
        found = {n: re.search(rf"(?:^|; ){re.escape(n)}: ([^;]*)", refused) for n in names}
        return m["who"] or "", {n: provider_log.why(x[1]) for n, x in found.items() if x}
    return read


def _by_core(first: str):
    """The same of the words of Hermes itself. Most failures there do not say of which service, and the owner may have chosen another one since:
    they are put to `first` where it was the last service to answer before them, else to None."""
    ids, last = {label.lower(): i for i, label in CORE.items()}, [""]

    def read(said: str):
        m = ANSWERED.match(said)
        if m:
            who = (m[1] or m[2]).lower()
            who = IN_LOG.get(who, who)
            if who != "local" or first == "local":
                last[0] = who
            return who, {}
        whose = first if first and last[0] == first else None
        if said.startswith(RECOVERED):
            return None, {whose: ""}
        if not said.startswith(NOBODY):
            return None
        named = FAILED.match(said)
        return "", {ids.get(named[1].lower()) if named else whose: provider_log.why(said)}
    return read


def _read_log(read, names: list[str] | None) -> dict | None:
    """{"since", "count": {name: answers}, "refused": {name: (when, why)}, "last": (name, when), "nobody": times, "gone": answers of who is
    not in the chain, "stood_in": failures nobody knows whose, after which Whisper answered}; None = the log could not be read, and without a "since" there is none or it is empty. Without `names` everybody who has answered is counted. "refused" is only who has not
    answered since. What came later is told by the order of the lines: several fit into a second."""
    since = None
    out: dict = {"count": dict.fromkeys(names or (), 0), "refused": {}, "last": None, "nobody": 0, "gone": 0, "stood_in": 0}
    for name in LOGS:
        try:
            with (home() / name).open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    record = _RECORD.match(line)
                    if not record:
                        continue
                    since = since or parse_ts(record.group(1))
                    found = read(line[record.end():].rstrip("\n"))
                    if not found:
                        continue
                    at, (who, refused) = parse_ts(record.group(1)) or 0, found
                    if who == "":
                        out["nobody"] += 1
                    elif who and names is not None and who not in out["count"]:
                        out["gone"] += 1
                    elif who:
                        out["count"][who] = out["count"].get(who, 0) + 1
                        out["last"] = (who, at)
                        out["refused"].pop(who, None)
                    if who is None and None in refused:
                        out["stood_in"] += 1
                    for n, why in refused.items():
                        if n in out["count"]:
                            out["refused"][n] = (at, why)
        except FileNotFoundError:       # or moved on to the next name a moment ago
            continue
        except OSError:                 # half of the answers would look like all of them
            return None
    return {**out, "since": since}


def collect(cfg: Config) -> list[dict]:
    """The chains without a word of HTML, each {"title", "note", "steps", "state", "live", "log", "asked", "core"}."""
    chains, wanted = [], (cfg.given.get("speech") or {}).get("chains") is not None
    for said in cfg.get("speech.chains", []):
        if speech_chain_error(said):        # validate() has named it
            continue
        about, pattern = said.get("about") or {}, said.get("log_regex")
        live = said.get("from") == "stt"
        steps, state, core = _in_use(cfg, about) if live else ([_step(s, about) for s in said["steps"]], "", False)
        names, log, asked = [s["id"] for s in steps], None, bool(pattern and steps) or core
        if pattern and steps:
            log = recall(("speech-log", pattern, *names), lambda: _read_log(_by_owner(re.compile(pattern), names), names))
        elif core:
            log = recall(("speech-log", "", state, *names), lambda: _read_log(_by_core(names[0] if names else ""), names if steps else None))
            if state == "auto" and log:     # whom Hermes took is known only from what it wrote down
                steps = [{**_step({"name": n}, about), "role": _TAKEN, **({"name": _HERE} if n == "local" else {})} for n in sorted(log["count"], key=log["count"].get, reverse=True)]
        if not (wanted or steps or log and log["nobody"]):      # nobody speaks to this agent, or nothing is known: no reason for a card
            continue
        chains.append({"title": said.get("title"), "note": said.get("note"), "steps": steps, "state": state, "live": live, "log": log,
                       "asked": asked, "core": core and not pattern})
    return chains


# ── what the reader sees ──────────────────────────────────────────────

def _time(at: float) -> str:
    return date_fmt(datetime.fromtimestamp(at, tz()), "%d.%m %H:%M")


def _words(cfg: Config, lang: str, value) -> str:
    """What the owner wrote, or what this module says by itself."""
    if value is _LAST:
        return _("when the service above fails on a voice message, if it is installed")
    return _("taken by Hermes") if value is _TAKEN else _("Whisper on this machine") if value is _HERE else cfg.text(value, lang)


def _row(cfg: Config, lang: str, i: int, step: dict, log: dict | None) -> str:
    last = log["last"] if log else None
    refused = log["refused"].get(step["id"]) if log else None
    cls, pip, notes = "lnk", "pip off", [esc(_words(cfg, lang, step["note"]))] if step["note"] else []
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
    rank = _words(cfg, lang, step["role"]) or (_("reserve {n}").format(n=i) if i else _("goes first"))
    name = f'{_words(cfg, lang, step["name"])} {step["model"]}'.strip()
    seen = log and (last or log["nobody"] or log["gone"])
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
    if log and not log["since"]:
        said.append(_("Who answers is not known: there is no log of the agent, or it is empty."))
    elif log:
        since = date_fmt(datetime.fromtimestamp(log["since"], tz()))
        if not (log["last"] or log["nobody"] or log["gone"]):
            said.append(_("In the log nothing was recognised since {d}: which model answers is not known.").format(d=since))
        else:
            said.append(_("Counted from the log, since {d}.").format(d=since)
                        + (" " + _("Not recognised by any model: {n}.").format(n=log["nobody"]) if log["nobody"] else "")
                        + (" " + _("By a model that is no longer in the chain: {n}.").format(n=log["gone"]) if log["gone"] else "")
                        + (" " + _("The service chosen at that time failed and Whisper stood in: {n}.").format(n=log["stood_in"]) if log["stood_in"] else "")
                        + (" " + _("A long recording is counted by its parts.") if chain["core"] else ""))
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
        cards += (f'<div class="card"><h3>{esc(cfg.text(chain["title"], lang) or _("Voice messages"))}</h3>' + (f'<p class="own">{esc(note)}</p>' if note else "")
                  + (f'<div class="chainv">{rows}</div>' if rows else "") + f'<div class="algo">{esc(" ".join(_foot(chain)))}</div></div>')
    return (f'<div class="sec"><div class="sec-h"><h2>{_("Speech recognition")}</h2><span class="ln"></span>'
            f'<span class="note">{_("who turns speech into text · on failure — the next one")}</span></div><div class="grid{" g2" if len(chains) > 1 else ""}">{cards}</div></div>')
