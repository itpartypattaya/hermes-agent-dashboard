"""The Config view inside Hermes: what is set in config.yaml, by subject, and first of all what was changed.

Half of a config.yaml can say the same as the defaults of Hermes (293 settings of 573 on a real agent), so the file alone does not
say what was changed. The defaults come with the start of the build (cfg.defaults): the plugin reads them inside Hermes, this module
imports nothing of the core. Without them everything is shown and nothing is called a change.

The page may be shown to somebody, so a value is shown only if it looks like a setting: yes or no, a number, a word such as a model, a
time or a zone. Everything else is said to be there, and how much of it. In the sections anybody can write into (plugins,
messengers, MCP servers, whatever this page does not know) and in those made for secrets a word is shown only if it is one of
WORDS, and a number only if it is small or by its name a size. What is the same in every Hermes, a default or the name of a
section it ships, says nothing about the owner and is shown.
"""
from __future__ import annotations

import re
import sys
from typing import NamedTuple

from .common import esc, home
from .config import Config
from .i18n import _, pl, punctuate
from .read_yaml import read_yaml
from .render import script_tag, view_head
from .setting_notes import notes

MOST = 1000             # rows; more is not a page to read, and the frame of Hermes has a limit
DEEPEST = 8
OPEN_LINES = 40         # sections after so many lines are folded

# {group: the sections of config.yaml whose words are Hermes' own}. The sections of "chats" and "plugins" are left open to others.
GROUPS = {
    "model": "model providers custom_providers fallback_providers fallback_model fallback credential_pool_strategies model_catalog model_overrides "
             "models_dev auxiliary moa openrouter bedrock vertex nous local_runtime prompt_caching delegation smart_model_routing",
    "agent": "agent toolsets tools tool_output tool_loop_guardrails goals loops code_execution kanban context_file_max_chars context_file_read_timeout "
             "file_read_max_chars max_concurrent_sessions max_live_sessions cron timezone",
    "memory": "memory compression context session sessions session_reset checkpoints skills curator",
    "safety": "approvals command_allowlist security privacy hooks_auto_accept secrets vault auth proxy",
    "tools": "terminal web browser x_search vision computer_use bot_desktop lsp worktrees worktree_min_free_gb attachments mcp mcp_discovery_timeout "
             "mcp_single_query_discovery_timeout image_gen",
    "voice": "tts stt voice wake_word",
    "look": "display dashboard webapp desktop streaming human_delay onboarding paste_collapse_threshold paste_collapse_threshold_fallback "
            "paste_collapse_char_threshold",
    "chats": "gateway platforms platform_toolsets platform_hints telegram discord slack whatsapp signal matrix mattermost line weixin qqbot email "
             "hosted_rooms bot_mode quick_commands group_sessions_per_user unauthorized_dm_behavior",
    "plugins": "plugins mcp_servers hooks",
    "system": "database runtime logging network monitoring telemetry updates doctor _config_version known_plugin_toolsets _left_core_installed "
              "_left_core_scoped _default_plugins_installed",
}
GROUP_OF = {section: group for group, sections in GROUPS.items() for section in sections.split()}
OPEN = frozenset(("chats", "plugins", "other"))
OPEN_SECTIONS = frozenset("secrets auth vault proxy command_allowlist".split())
FRAMES = frozenset("extra config settings options entries tools".split())   # maps of settings; a map under any other name may be one of people
NAMES_OF_PLUGINS = (["plugins", "enabled"], ["plugins", "disabled"])        # the capability map names them too
WORDS = frozenset("auto on off none default all new never always manual smart ask allow deny pair open closed local cloud remote polling webhook websocket socket "
                  "stdio http https sse oauth low medium high minimal debug info warning error text markdown html".split())

# ── what is not shown ─────────────────────────────────────────────────

_SECRET = frozenset("key keys token tokens secret secrets pass passwd password passwords passphrase credential credentials auth authorization bearer "
                    "cookie cookies jwt dsn webhook pin otp pat salt signature".split())
_SECRET_PART = re.compile(r"passw|passphrase|secret|credential|api_?key|(?:access|auth|bot|client|private|session)_?(?:key|token|string)", re.I)
_PERSON = frozenset("id ids chat chats user users username nickname channel channels room rooms guild guilds group groups thread threads topic topics owner "
                    "owners admin admins phone phones email emails mail handle handles contact contacts recipient recipients sender senders people person "
                    "family human deliver delivery origin account accounts address name names allowlist".split())
# What the owner wrote, or hands to a program: only how much of it there is
_CONTENT = frozenset("env environment headers args command commands cmd query params cookies body prompt prompts personality personalities "
                     "instructions description hint hints allowlist".split())
_PLAIN = frozenset("record_key model_id voice_id".split())                  # named like a key or an id, and neither
_SIZE = frozenset("bytes tokens chars size max min limit length window budget ms seconds secs timeout threshold port ttl interval count percent lines".split())
_KNOWN_KEY = re.compile(r"(?<![A-Za-z0-9])(?:sk|pk|rk|gh[a-z]|github_pat|xox[a-z]|hf|gsk|ctk|glpat|nvapi|tvly|pplx|AIza|AKIA|eyJ)[-_]?(?=[A-Za-z_-]*\d)[A-Za-z0-9_-]{8,}")
_MODE = re.compile(r"[a-z][a-z_-]{0,23}")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_./-]{0,47}")
_WORD = re.compile(r"[A-Za-z0-9*_][A-Za-z0-9._:/,+*%-]{0,79}")
_TIMES = re.compile(r"[0-9*/,:.%+ -]{1,40}")                              # 0 3 * * 1-5, 23:00 - 07:30
_VARIABLE = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}")
_VARIABLE_NAME = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")
_ADDRESS = re.compile(r"([a-z][a-z0-9+.-]{1,11})://(?:[^/?#\s]*@)?([A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(:\d{1,5})?(.*)", re.S | re.I)
_LOCAL = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}(?::\d{1,5})?")
_FOLDER = re.compile(r"(?:~|\.{1,2}|\$\w+|\$\{\w+\}|[A-Za-z]:)?[\\/]")
_DATE = re.compile(r"(?<!\d)20\d\d[01]\d[0-3]\d(?!\d)")                    # claude-haiku-4-5-20251001


def _words(name: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", name)]


def _random(text: str) -> bool:
    """Looks like a key, an id or a phone number and not like a word somebody chose."""
    if _KNOWN_KEY.search(text):
        return True
    plain = _DATE.sub("", text)
    if re.search(r"\d{6}", plain) or (sum(c.isdigit() for c in plain) > 8 and not re.search("[A-Za-z:]", plain)):
        return True
    for chunk in re.split(r"[^A-Za-z0-9]+", plain):
        turns = len(re.findall(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", chunk))
        cases = len(re.findall(r"[a-z][A-Z]|[A-Z][a-z]", chunk))
        if len(chunk) > 23 or (len(chunk) > 9 and (turns > 2 or cases > 4)):
            return True
    return False


def _name(name) -> str:
    """The name of a setting. In a map of chats or of people it is an id or a person."""
    text = str(name)
    return text if _NAME.fullmatch(text) and not _random(text) else _("‹hidden›")


def address(text: str) -> str:
    """The scheme and the host of an address. What is before and after them may be a login, a folder or a key."""
    found = _ADDRESS.fullmatch(text.strip())
    if not found:
        return text.strip().split("://", 1)[0] + "://…"
    scheme, host, port, rest = found.groups()
    return f"{scheme}://{_('‹hidden›') if _random(host) else host}{port or ''}" + ("/…" if rest.strip("/") else "")


def _text(text: str) -> tuple[str, bool]:
    """(what to show for a text, whether something was left out)."""
    if re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", text):
        shown = address(text)
        return shown, shown != text.rstrip("/")
    if _FOLDER.match(text):
        return _("a folder or a file"), True        # its last part may be the name of a person as well as the first
    if _LOCAL.fullmatch(text) or (_TIMES.fullmatch(text) and not _random(text)):
        return text, False
    if _WORD.fullmatch(text):
        return (_("‹hidden›"), True) if _random(text) else (text, False)
    return pl(len(text), _("text, {n} character|text, {n} characters")), True


def _value(names: list[str], value, open_to_all: bool) -> tuple[str, bool]:
    """(what to show for a value that is not a map to go into, whether something was left out)."""
    if value is None or value == [] or value == {} or (isinstance(value, str) and not value.strip()):
        return _("empty"), False
    if isinstance(value, bool):
        return (_("yes") if value else _("no")), False
    own = next((n for n in reversed(names) if not n.isdigit()), "")
    # the section itself is not counted: `secrets.bitwarden.enabled` is no secret. A model or a provider may have a name.
    counted = [n for n in names[1:] or names if n not in _PLAIN and not (n == "name" and GROUP_OF.get(names[0]) == "model")]
    said = {w for n in counted for w in _words(n)}
    secret = bool(said & _SECRET) or any(_SECRET_PART.search(n) for n in counted)
    if isinstance(value, str) and re.fullmatch(r"\d{1,15}", value.strip()):
        value = int(value)
    if isinstance(value, (int, float)):
        size = bool(set(_words(own)) & _SIZE)
        if not size and (secret or said & _PERSON or abs(value) >= (100 if open_to_all else 1_000_000) or value < -1000):
            return _("‹hidden›"), True
        return f"{value:g}" if isinstance(value, float) else str(value), False
    if isinstance(value, (list, tuple, dict)):
        if not isinstance(value, dict) and not secret and not said & (_PERSON | _CONTENT) and len(value) <= 8:
            shown = [_value(names, one, open_to_all) for one in value if not isinstance(one, (list, tuple, dict))]
            if len(shown) == len(value) and not any(left_out for _shown, left_out in shown):
                return ", ".join(text for text, _left_out in shown), False
        return pl(len(value), _("{n} entry|{n} entries")), True
    text = str(value).strip()
    if text in WORDS or _VARIABLE.fullmatch(text) or (own.endswith("_env") and _VARIABLE_NAME.fullmatch(text) and not _random(text)):
        return text, False                          # of a variable this is the name, not what is in it
    if not open_to_all and not secret and _words(own)[-1:] == ["mode"] and _MODE.fullmatch(text):
        return text, False                          # voice_chat_mode is how, not who
    if open_to_all or secret or said & _PERSON:
        return _("‹hidden›"), True
    if said & _CONTENT:
        return pl(len(text), _("text, {n} character|text, {n} characters")), True
    return _text(text)


def _empty(value) -> bool:
    return value is None or value == [] or value == {} or (isinstance(value, str) and not value.strip())


def _shipped(value) -> tuple[str, bool]:
    """The same as _value(), for what stands in every Hermes: nothing to hide, only to shorten."""
    if isinstance(value, bool):
        return (_("yes") if value else _("no")), False
    if isinstance(value, (int, float)):
        return f"{value:g}" if isinstance(value, float) else str(value), False
    if isinstance(value, (list, tuple, dict)):
        if not isinstance(value, dict) and len(value) <= 8 and not any(isinstance(one, (list, tuple, dict)) for one in value):
            return ", ".join(_shipped(one)[0] for one in value), False
        return pl(len(value), _("{n} entry|{n} entries")), True
    text = str(value).strip()
    if "://" in text:
        return address(text), address(text) != text.rstrip("/")
    return (text, False) if len(text) <= 60 and "\n" not in text else (pl(len(text), _("text, {n} character|text, {n} characters")), True)


# ── what differs from Hermes ──────────────────────────────────────────

NO_DEFAULT = object()       # Hermes does not know the setting: a plugin, a server, something written by hand
NOT_SET = object()          # it does, and has nothing there: `model` is an empty text, `fallback_providers` an empty list


def _default_of(key, default):
    """The default of one entry of a map or a list, from the default of the whole."""
    if default is NO_DEFAULT or default is NOT_SET:
        return default
    if isinstance(default, dict):
        return default.get(key, NO_DEFAULT)
    if isinstance(default, (list, tuple)) and isinstance(key, int) and key < len(default):
        return default[key]
    return NOT_SET


def _same(value, default) -> bool:
    if _empty(value) or _empty(default):
        return _empty(value) and _empty(default)
    if isinstance(value, bool) or isinstance(default, bool):
        return value is default
    return value == default or (isinstance(value, (str, int, float)) and isinstance(default, (str, int, float)) and str(value).strip() == str(default))


class Row(NamedTuple):
    """One setting as the reader sees it. Nothing in it is hidden from him: what was left out is not here either."""
    group: str
    parts: tuple            # the names on the way to it
    value: str
    left_out: bool          # whether something of it is not shown
    state: str              # changed, added (Hermes has no default for it), same; "" if the defaults are not known
    default: str            # of a changed one
    empty: bool

    @property
    def name(self) -> str:
        return ".".join(self.parts)


def rows(data, defaults=None) -> list[Row]:
    """Every setting of config.yaml, in the order of the groups. `defaults`: the DEFAULT_CONFIG of the core, if it is known."""
    out: list[Row] = []
    compared = isinstance(defaults, dict) and bool(defaults)

    def add(group: str, names: list[str], shown: list[str], value, default, open_to_all: bool) -> None:
        text, left_out = _value(names, value, open_to_all)
        state = by_default = ""
        if compared:
            if default is NO_DEFAULT:
                state = "same" if names[0].startswith("_") else "added"         # the notes of Hermes for itself
            elif default is not NOT_SET and _same(value, default):
                state = "same"
                if not _empty(value):
                    text, left_out = _shipped(default)
            else:
                state = "changed"
                by_default = _("nothing set") if default is NOT_SET or _empty(default) else _shipped(default)[0]
        out.append(Row(group, tuple(shown), text, left_out or shown != names, state, by_default, _empty(value)))

    def go(group: str, names: list[str], shown: list[str], value, default, depth: int) -> None:
        if len(out) >= MOST:
            return
        open_to_all = names not in NAMES_OF_PLUGINS and names[0] != "platform_toolsets" and (group in OPEN or names[0] in OPEN_SECTIONS)
        inside = set(_words(names[-1])) if len(names) > 1 or names[0] in _CONTENT else set()
        own = default if isinstance(default, dict) else {}
        of_people = bool(inside & _PERSON)
        closed = bool(inside & (_SECRET | _CONTENT)) or (of_people and not own) or depth >= DEEPEST
        if isinstance(value, dict) and value and not closed:
            # platforms.telegram and mcp_servers.notes are names of things, telegram.extra.<whoever it is> need not be
            things = not open_to_all or (names[0] in ("platforms", "mcp_servers", "plugins") and len(names) == 1) or names == ["plugins", "entries"]
            for key, one in value.items():
                known = key in own or (not of_people and (things or not isinstance(one, dict) or str(key) in FRAMES))
                go(group, names + [str(key)], shown + [_name(key) if known else _("‹hidden›")], one, _default_of(key, default), depth + 1)
        elif isinstance(value, (list, tuple)) and not closed and any(isinstance(one, dict) for one in value):
            for number, one in enumerate(value, 1):
                go(group, names + [str(number)], shown + [str(number)], one, _default_of(number - 1, default), depth + 1)
        else:
            add(group, names, shown, value, default, open_to_all)

    sections = sorted(data.items(), key=lambda kv: list(GROUPS).index(GROUP_OF.get(str(kv[0]), "")) if str(kv[0]) in GROUP_OF else len(GROUPS)) \
        if isinstance(data, dict) else []
    for section, value in sections:
        go(GROUP_OF.get(str(section), "other"), [str(section)], [_name(section)], value, _default_of(section, defaults) if compared else NO_DEFAULT, 0)
    return out


# ── several settings that say one thing ───────────────────────────────

class Together(NamedTuple):
    name: str
    what: str               # how much is in it
    values: list
    default: str
    rows: list


def together(found: list[Row]) -> list:
    """The rows, with a chain of models as one entry and the side jobs that go to the same model as another."""
    chains: dict[tuple, list] = {}
    jobs: dict[tuple, dict] = {}
    for row in found:
        if len(row.parts) > 2 and row.parts[-1] == "model" and row.parts[-2].isdigit():
            chains.setdefault(row.parts[:-2], []).append(row.value)
        if len(row.parts) == 3 and row.parts[0] == "auxiliary" and row.parts[2] in ("provider", "model"):
            jobs.setdefault(row.parts[:2], {})[row.parts[2]] = row
    models: dict[tuple, list] = {}
    for job, says in jobs.items():
        if "model" in says and not says["model"].empty:
            models.setdefault(tuple(says[k].value for k in ("provider", "model") if k in says), []).append(job)

    out: list = []
    done: dict[tuple, Together] = {}

    def put(key: tuple, row: Row, make) -> None:
        if key not in done:
            done[key] = make()
            out.append(done[key])
        done[key].rows.append(row)

    for row in found:
        chain = next((c for c in chains if len(chains[c]) > 1 and row.parts[:len(c)] == c), None)
        model = next((m for m, of in models.items() if len(of) > 1 and row.parts[:2] in of), None)
        if chain:
            put(chain, row, lambda: Together(".".join(chain), pl(sum(r.parts[:len(chain)] == chain for r in found), _("{n} setting|{n} settings")),
                                             chains[chain], row.default, []))
        elif model:
            put(model, row, lambda: Together("auxiliary.*", pl(len(models[model]), _("{n} side job|{n} side jobs")), [" · ".join(model)],
                                             ", ".join(dict.fromkeys(jobs[j]["provider"].default for j in models[model] if "provider" in jobs[j] and jobs[j]["provider"].default)), []))
        else:
            out.append(row)
    return out


# ── the page ──────────────────────────────────────────────────────────

def _titles() -> dict:
    return {
        "model": (_("Model and reserves"), _("who answers, who steps in, and which model does the side work")),
        "agent": (_("How the agent works"), _("its tools, the limits of one answer, cron jobs and the time zone")),
        "memory": (_("Memory and long conversations"), _("what is remembered, when a long chat is compressed, skills")),
        "safety": (_("Safety"), _("what the agent has to ask about, and what is kept out of chats and logs")),
        "tools": (_("Terminal, web and other tools"), _("where commands run, how the agent searches and reads pages")),
        "voice": (_("Voice"), _("speech to text and back")),
        "look": (_("Display"), _("how answers look in the app and in the terminal")),
        "chats": (_("Messengers"), _("where the agent can be written to; names and ids are not shown")),
        "plugins": (_("Plugins and MCP servers"), _("what is added to Hermes; the texts in it are not shown")),
        "system": (_("Under the hood"), _("database, logs, updates")),
        "other": (_("Other sections"), _("this page does not know them, so their texts are not shown")),
    }


STATES = ("changed", "added", "all")

JS = """(function(){
  var root = document.getElementById("cfall"), q = document.getElementById("cfq"), empty = document.getElementById("cfempty"), before = null;
  function all(what, where){ return [].slice.call((where || root).querySelectorAll(what)); }
  /* as one types it: without accents, the dots of a Russian letter, the vowel signs of Arabic, the marks that hold a name together
     there, and the narrow spaces and the curly apostrophe of French */
  function plain(text){
    return text.toLowerCase().normalize("NFD").replace(/[\\u0300-\\u036f\\u0640\\u064b-\\u065f\\u2066-\\u2069]/g, "")
      .replace(/[\\u00a0\\u202f]/g, " ").replace(/[\\u2019\\u02bc]/g, "'");
  }
  /* whether a group is open is said by its button too */
  function told(group){
    var b = group.querySelector(".cfhd button");
    if(b) b.setAttribute("aria-expanded", String(group.classList.contains("open") || group.classList.contains("found")));
  }
  function show(state){
    if(!root.dataset.show) return;
    root.dataset.show = state;
    all("button[data-show]").forEach(function(b){ b.setAttribute("aria-pressed", String(b.dataset.show === state)); });
  }
  function find(){
    var needle = plain(q.value).trim(), any = !needle, secs = all(".cfsec"), groups = all("tbody");
    /* a search goes through everything, whatever was chosen, and leaves the page as it was */
    if(needle && !before){ before = {show: root.dataset.show, open: secs.map(function(s){ return s.open; }),
      groups: groups.map(function(t){ return t.classList.contains("open"); })}; show("all"); }
    secs.forEach(function(s, i){
      var shown = false;
      all("tbody", s).forEach(function(t){
        var inner = false;
        all(".cfrow", t).reverse().forEach(function(r){
          var ok = !needle || plain(r.textContent).indexOf(needle) >= 0;
          if(needle && r.classList.contains("cfhd")){
            /* the line above says it itself: the group is what was looked for, and all of it stays there to be opened */
            if(ok){ inner = false; all(".cfin", t).forEach(function(one){ one.classList.remove("miss"); }); }
            else ok = inner;
          }
          r.classList.toggle("miss", !ok);
          if(ok && needle && r.classList.contains("cfin")) inner = true;
          shown = shown || ok;
        });
        t.classList.toggle("found", inner);
        told(t);
      });
      s.classList.toggle("miss", !shown);
      if(needle) s.open = shown; else if(before) s.open = before.open[i];
      any = any || shown;
    });
    if(!needle && before){
      groups.forEach(function(t, i){ t.classList.toggle("open", before.groups[i]); told(t); });
      show(before.show); before = null;
    }
    empty.style.display = any ? "none" : "block";
  }
  q.addEventListener("input", find);
  root.addEventListener("click", function(e){
    var b = e.target.closest("button");
    if(!b) return;
    if(b.dataset.show){ q.value = ""; find(); show(b.dataset.show); return; }
    var t = b.closest("tbody"), open = t.classList.contains("open") || t.classList.contains("found");
    t.classList.remove("found");
    t.classList.toggle("open", !open);
    told(t);
  });
})();"""


def _section(body: str) -> str:
    return f'<section class="view" id="v-cfg">{body}</section>'


def unreadable(cfg: Config) -> str:
    return _section(view_head(cfg, _("Configuration"), _("Config"), _("What is set in config.yaml of this agent."))
                    + f'<div class="card"><h3>{_("config.yaml could not be read")}</h3>'
                      f'<p style="margin:0">{_("Hermes itself may read it: hermes config check says whether it is in order.")}</p></div>')


def _states(found: list[Row]) -> str:
    """For the style sheet: in which of the three lists the thing is."""
    return " ".join(state for state in ("changed", "added", "same") if any(row.state == state for row in found))


def _setting(name: str) -> str:
    way, dot, last = name.rpartition(".")
    return f'<code class="cfk"><bdi><span>{esc(way + dot)}</span>{esc(last)}</bdi></code>'


def _why(said: str) -> str:
    """The sentence under a name. The marks of its language are put here: the page leaves this section as it is, for the values."""
    return punctuate(f'<span class="cfwhy">{esc(said)}</span>') if said else ""


def _line(row: Row, said: str, kind: str = "") -> str:
    beside = {"changed": f"<bdi>{esc(row.default)}</bdi>", "added": "—", "same": _("the same")}
    return (f'<tr class="cfrow{kind}" data-s="{row.state}"><td>{_setting(row.name)}{_why(said)}</td><td class="cfv{" out" if row.left_out else ""}"><bdi>{esc(row.value)}</bdi></td>'
            + (f'<td class="cfd">{beside[row.state]}</td>' if row.state else "") + "</tr>")


def _table(found: list[Row]) -> str:
    compared = bool(found[0].state)
    said = notes()
    body = lines = ""
    for one in together(found):
        if isinstance(one, Row):
            lines += _line(one, said.get(one.name, ""))
            continue
        values = "".join(f"<span><bdi>{esc(value)}</bdi></span>" for value in one.values)
        body += (f"<tbody>{lines}</tbody>" if lines else "") + (
            f'<tbody><tr class="cfrow cfhd" data-s="{_states(one.rows)}"><td><button type="button" aria-expanded="false">{_setting(one.name)}<i>{esc(one.what)}</i></button>{_why(said.get(one.name, ""))}</td>'
            f'<td class="cfv">{values}</td>' + (f'<td class="cfd"><bdi>{esc(one.default) or "—"}</bdi></td>' if compared else "") + "</tr>"
            + "".join(_line(row, said.get(row.name, "") if one.name == "auxiliary.*" else "", " cfin") for row in one.rows) + "</tbody>")
        lines = ""
    body += f"<tbody>{lines}</tbody>" if lines else ""
    beside = f'<th>{_("Default of Hermes")}</th>' if compared else ""
    return f'<table class="cfset"><thead><tr><th>{_("Setting")}</th><th>{_("Value")}</th>{beside}</tr></thead>{body}</table>'


def view(cfg: Config) -> str:
    path = home() / "config.yaml"
    try:
        data = read_yaml(path.read_bytes().decode("utf-8-sig", "replace")) if path.is_file() else None
        if not isinstance(data, (dict, type(None))):
            raise ValueError("not a mapping")
        found = rows(data, cfg.defaults)
    except Exception as error:  # noqa: BLE001 — two libraries with errors of their own; the message quotes the file, the log is not private
        print(f"[section] config-map: config.yaml not read ({type(error).__name__})", file=sys.stderr)
        return unreadable(cfg)
    if not found:
        return _section(view_head(cfg, _("Configuration"), _("Config"), _("What is set in config.yaml of this agent. What is not here runs on the defaults of Hermes."))
                        + f'<div class="card"><p style="margin:0">{_("Nothing is set yet.")}</p></div>')
    compared = bool(found[0].state)
    lead = (_("What is set on this agent, and what Hermes does by itself. What is not in config.yaml runs on the defaults of Hermes.") if compared
            else _("What is set in config.yaml of this agent. What is not here runs on the defaults of Hermes."))
    lead += " " + _("Keys, ids, people, folders and texts are left out: it is only said that they are there.")
    meta = [] if compared else [_("This Hermes did not tell its defaults, so everything that is set is shown.")]
    if len(found) >= MOST:
        meta.append(_("only the first {n} are shown").format(n=MOST))

    in_state = {"changed": [r for r in found if r.state == "changed"], "added": [r for r in found if r.state == "added"], "all": found}
    chosen = next(state for state in STATES if in_state[state])
    buttons = ""
    if compared:
        names = {"changed": _("Changed"), "added": _("Added"), "all": _("Everything")}
        buttons = f'<div class="cfst" role="group" aria-label="{esc(_("Which settings to show"))}">' + "".join(
            f'<button type="button" data-show="{state}" aria-pressed="{"true" if state == chosen else "false"}">{names[state]} <b>{len(in_state[state])}</b></button>'
            for state in STATES) + "</div>"

    body, lines = "", 0
    for group, (title, note) in _titles().items():
        own = [row for row in found if row.group == group]
        if not own:
            continue
        shown = own if chosen == "all" else [row for row in own if row.state == chosen]
        numbers = "".join(f'<span class="cfn" data-n="{state}">{text}</span>' for state, text in (
            *((state, _("{n} of {all}").format(n=sum(row.state == state for row in own), all=len(own))) for state in ("changed", "added") if compared), ("all", len(own))))
        body += (f'<details class="cfsec" data-s="{_states(own)}"{" open" if lines < OPEN_LINES else ""}><summary><h2>{esc(title)}</h2><span class="cfnote">{esc(note)}</span>{numbers}</summary>'
                 f'<div class="tw">{_table(own)}</div></details>')
        lines += len(together(shown))
    search = (f'<div class="controls cfctl">{buttons}<input id="cfq" type="search" placeholder="{esc(_("Search by name, meaning or value…"))}" aria-label="{esc(_("Search by name, meaning or value…"))}"></div>'
              + (f'<p class="cfhint">{_("Hermes has no default for these: they belong to plugins and servers, or were written by hand.")}</p>' if compared else "")
              + f'<div id="cfempty" class="cfempty" style="display:none">{_("Nothing found.")}</div>')
    shows = f' data-show="{chosen}"' if compared else ""
    return _section(view_head(cfg, _("Configuration"), _("Config"), esc(lead), esc(" · ".join(meta)))
                    + f'<div id="cfall"{shows}>{search}{body}</div>' + script_tag(JS))
