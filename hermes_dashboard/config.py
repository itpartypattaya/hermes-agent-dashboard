"""dashboard.json — the single place for everything agent-specific.

The engine never hardcodes an agent name, a chat id, a provider price or a
cron job id. All of that comes from a JSON file (see dashboard.example.json).
Unknown keys are ignored, missing keys fall back to defaults, so a minimal
config is `{}` — the dashboard then still renders, just with generic labels
and without the curated extras.

Loading order: `--config` argument → `HERMES_DASHBOARD_CONFIG` env →
`$HERMES_HOME/dashboard/dashboard.json` → defaults only.
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .i18n import _, canonical

DEFAULTS: dict[str, Any] = {
    "agent": {
        "name": "Hermes",
        "glyph": "◆",
        "host_label": "hermes agent",
        "tagline": {"en": "System dashboard · Hermes Agent", "ru": "Системный дашборд · Hermes Agent",
                    "zh": "系统仪表盘 · Hermes Agent"},
        "description": {
            "en": "Live server status, security, models and their usage, memory and automation.",
            "ru": "Живой статус сервера, безопасность, модели и их использование, память и автоматика.",
            "zh": "服务器实时状态、安全、模型及其用量、记忆与自动化。",
        },
        "people": [],                     # [{"label": "Alice", "handle": "@alice"}]
        "favicon": "assets/favicon.ico",   # data: URI in every page; "" = no icon
        "config_repo_label": "",          # e.g. "my-agent-config (private)"
    },
    "paths": {
        "hermes_home": "~/.hermes",
        "out_dir": "./public",            # index.html + index.<lang>.html + connectors.html
        "venv_python": "",                # python of the running Hermes venv (config map)
        "hermes_cli": "",                 # the `hermes` command to ask about keys, quotas and balances;
                                           # empty = found by itself, "off" = do not ask
        "node": "",                       # optional: node binary for the config-map JS self-check
        "budgets_env": "dashboard/budgets.env",
        "config_descriptions": {},        # {"en": "dashboard/config-descriptions.en.json", "ru": ...}
        "history_csv": "cache/dashboard-history.csv",
        "gateway_unit": "hermes-gateway",  # systemd unit behind the Gateway tile
        "settings_url": "settings/",      # link in the sidebar; "" hides it
    },
    "i18n": {"default": "en", "languages": ["en", "ru", "zh"]},
    "timezone": {"name": "UTC", "offset_hours": 0, "label": "UTC"},
    # No provider is assumed: a wrong guess would silently label real money as free (or
    # the reverse). What is empty here is taken from config.yaml (the main model, the
    # reserve chain) and from what Hermes recorded about each call (its price, whether a
    # subscription covers it) — common.primary() and common.reserves(); what neither says
    # the page calls unknown. A value in dashboard.json always wins — see
    # dashboard.example.json for a filled-in example.
    "providers": {
        "primary": {
            "id": "",                           # exact sessions.billing_provider of the main model
            "label": "",                        # empty = the name of the provider
            "billing": "",                      # subscription | usage | free, empty = by the records of Hermes
            "subscription_usd_month": 0,        # fixed $/month, 0 = no fixed part
            "subscription_since": "",           # YYYY-MM-DD, the day it began: what it has cost over all time is counted from it
            "weekly_input_budget": 0,           # scale of the weekly bar, 0 = no bar
            "ref_in_per_m": 0,                  # subscription: market reference, 0 = do not estimate savings;
            "ref_out_per_m": 0,                 # usage: the tariff where Hermes itself has no price
            "cost_cache": "",                   # usage: JSON with the real bill, as in providers.paid[]
            "quota_cache": "",                  # a copy of the quota for scripts of your own; the page needs none
        },
        # Paid (usage-billed) providers. `model_like` / `exclude_models` narrow the
        # billing_provider match when one provider id carries both a paid and a
        # free tier (a paid model slot vs a free key on the same provider).
        "paid": [],
        # What the core cannot know about a provider: {"id": billing_provider or the host of an endpoint of your own,
        # "currency": "USD"|"CNY", "per_month": a subscription, "in_per_m"/"out_per_m": the tariff for what the core
        # has no price for}. Adds to the chain of config.yaml, unlike `paid`.
        "prices": [],
        "cny_per_usd": 0,                       # yuan in a dollar, for prices in CNY; 0 = such a price is not known
        # Free tiers (never counted as money, never an incident)
        "free": [],
        # Sources where the primary model answers by default: a paid session from
        # these is a *forced* fallback (incident). CLI runs on a paid key are deliberate.
        # Empty = every messenger and scheduled job, see common.OWN_SOURCES.
        "fallback_sources": [],
        "cost_fresh_days": 6,
    },
    "sources": {                           # labels for sessions.source
        "telegram": "Telegram", "cron": "Cron · autonomous", "cli": "CLI",
        "subagent": "Subagents · delegate_task", "tool": "Tool sessions",
        "tui": "TUI", "line": "LINE", "api": "API",
    },
    "chats": {"names": {}},               # {"<chat id>": "Family chat"} — otherwise display_name from the DB
    "usage": {
        # Free OAuth connectors counted from messages.tool_name (LIKE patterns)
        "oauth_groups": [
            {"label": "Sheets / Drive / Docs", "like": "mcp_google_workspace%", "not_like": "%gmail%"},
            {"label": "Calendar", "like": "mcp_google_calendar%"},
            {"label": "Gmail", "like": "%gmail%"},
        ],
        # Collapse technical tool names into meaningful groups for "top tools"
        "tool_groups": [
            {"prefix": "mcp_google_workspace", "label": "Google Sheets/Drive"},
            {"prefix": "mcp_google_calendar", "label": "Google Calendar"},
            {"prefix": "mcp_notion", "label": "Notion"},
            {"prefix": "tg_", "label": "Telegram"},
        ],
        "stt_log_regex": "Transcribed",
    },
    # Speech recognition on the Overview, a card a chain: {"title", "note", "from": "stt"} = what config.yaml says now, or
    # {"title", "note", "steps": [{"name", "model", "role", "note"}]} = an order a script of yours keeps in its own code. [] = no cards.
    # Who answered is known for the services of Hermes. For a plugin "log_regex" finds it in agent.log: (?P<who>…) and, if the line
    # has it, (?P<refused>name: why; name: why).
    # "about": {"<name of a link>": {"note", "files": [what a model on this machine needs, from the home of the agent]}}
    "speech": {"chains": [{"from": "stt"}]},
    "cron": {
        "dream_job_id": "",                # nightly memory consolidation job → green event
        "watchdogs": [],                   # [{"id": "...", "label": "Tirith watchdog", "schedule": "every 15 min"}]
        "name_strip_prefixes": [],         # e.g. ["Agent:", "Family:"] — owner prefixes cut from job names
        "categories": [                    # first keyword match wins; key → CSS colour class
            {"key": "dream", "keywords": ["dream", "сон"], "class": "cy", "legend": {"en": "memory consolidation", "ru": "консолидация памяти", "zh": "记忆整理"}},
            {"key": "report", "keywords": ["report", "digest", "отчёт", "обзор", "дайджест"], "class": "am", "legend": {"en": "analytics & reports", "ru": "аналитика и отчёты", "zh": "分析与报告"}},
        ],
        "default_category": {"class": "lime", "legend": {"en": "reminders & other", "ru": "напоминания и прочее", "zh": "提醒及其他"}},
        "system_category": {"class": "n", "legend": {"en": "system", "ru": "система", "zh": "系统"}},
        # system crontab lines to plot: substring of the command → label
        "system_jobs": [
            {"match": "git-autosync", "label": {"en": "Config autosync", "ru": "Автосинк GitHub", "zh": "配置自动同步"}},
            {"match": "hermes-agent-dashboard", "label": {"en": "Dashboard regeneration", "ru": "Регенерация дашборда", "zh": "重建仪表盘"}},
            {"match": "hermes-dashboard", "label": {"en": "Dashboard regeneration", "ru": "Регенерация дашборда", "zh": "重建仪表盘"}},
        ],
    },
    "security": {
        "shield_file": "",                 # e.g. "SHIELD.md" — its git date is shown
        "shield_bullets": {"en": [], "ru": [], "zh": []},
        "evals_path": "",                  # e.g. "evals/prompt-injection/evals.json"
        "evals_bullets": {"en": [], "ru": [], "zh": []},
        # warnings only: what the agent was told to grep for stands in agent.log and is no failure
        "log_files": ["logs/errors.log.2", "logs/errors.log.1", "logs/errors.log"],
        # the scanner inside Hermes, up to 0.21.5, and the plugins that took its place: a check that failed and let the command through
        "tirith_regex": r"tirith\s+(?:path\s+resolved\s+to\s+None|spawn\s+failed|timed\s+out\s+after|returned\s+unexpected\s+exit\s+code)|tirith.*scanning\s+disabled"
                        r"|tirith:\s+scan\s+failed|tirith\s+check\s+because\s+fail_closed\s+is\s+off",
        "alert_channel_label": "",         # e.g. "ops channel" — where the watchdog posts
    },
    "memory": {
        "memory_file": "memories/MEMORY.md",
        "user_file": "memories/USER.md",
        # Used only when config.yaml declares no limit; 0 = the default of the core (gen_memory.CORE_LIMITS).
        "memory_char_limit_default": 0,
        "user_char_limit_default": 0,
        "backup_branch": "",               # e.g. "agent/state"
    },
    "connectors": {
        "skills_from_gitignore": True,     # "our" skills = allowlist entries !/skills/<name>/ in .gitignore
        "descriptions": {},                # {"sheets": {"en": "...", "ru": "..."}}
        "extra_cards": [],                 # curated cards: {"section": "channels|plugins|web|candidates", "nm":..., "sv":..., "status":..., "ds": {"en":..,"ru":..}}
    },
    "views": {
        # Google Fonts is the only request a page makes to anything but your own
        # server. Off = system fonts and a page that phones nobody.
        "web_fonts": True,"config_map": True, "connectors": True,
        # The memory map tab: every fact the agent keeps, its source and trust.
        # Off by default — it puts the whole memory behind the dashboard's password.
        "memory_map": False},
    "memory_map": {
        "plugin_dir": "",                  # the holographic plugin (has memory_map.py), relative to the agent home
        "store": "memory_store.db",        # ONE store; other scopes are never mixed in
        "python": "",                      # empty = paths.venv_python, else the dashboard's own python
        "timeout_s": 60,                   # a slower export fails this tab, not the build
        "dreaming": True,                  # also read the nightly review's questions about this store
    },
    "config_map": {"truth_ref": "origin/main"},
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if v is None:                   # `"paid": null` says as little as no line at all
            continue
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


# What budgets.env may hold where its writer is not trusted with more: numbers on the settings page, and in a file of
# another user only those the engine reads itself. Anything else can name a program or a file for one.
NUMBER_RE = re.compile(r"-?[0-9]+(\.[0-9]+)?")
OWN_BUDGETS = ("CODEX_WEEKLY_INPUT_BUDGET", "CODEX_SUB_USD_MO", "HERMES_DASHBOARD_QUOTA_ALERT_PCT")

# `python -m` looks for modules in the current folder first, which may be that of the agent. This starts a module without
# it and leaves the folder as it is, for relative paths: [python, "-c", START, module, arguments…]. Also in bin/.
START = ("import sys; sys.path[:1] == [''] and sys.path.pop(0); import runpy; sys.argv.pop(0); "
         "runpy.run_module(sys.argv[0], run_name='__main__', alter_sys=True)")

_ENV_LINE_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
# A language code is a filename component, a JS object key and a cookie value;
# one definition of what it may contain, shared by everything that parses one.
_LOCALES = Path(__file__).parent / "locales"
LANG_CHARS = r"[A-Za-z0-9_-]{1,8}"
_LANG_RE = re.compile("^" + LANG_CHARS + "$")


# Names that look like somebody's credentials. The dashboard's own children
# need exactly one credential family (the Anthropic admin key, below); anything
# else matching this belongs to the agent, not to us.
_SECRET_ENV_RE = re.compile(
    r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|_AUTH|OAUTH|SESSION|COOKIE|"
    r"^SSH_|^AWS_|^AZURE_|^GCP_|^GOOGLE_APPLICATION|^GITHUB_|^GH_)", re.I)

# Read from the environment by our own collectors — must survive the strip.
ADMIN_KEYS = ("HERMES_DASHBOARD_ANTHROPIC_ADMIN_KEY", "ANTHROPIC_ADMIN_KEY")
_CHILD_ENV_KEEP = ADMIN_KEYS


def has_admin_key(cfg: "Config") -> bool:
    return cfg.bill is not None or any(os.environ.get(k) for k in ADMIN_KEYS)


def child_environment(home: Path, extra: dict | None = None, credentials: bool = True) -> dict:
    """Environment for a process the dashboard spawns, minus other people's secrets.

    This is a *denylist*, deliberately, and the choice is worth explaining. A
    default-deny allowlist is the stronger shape, but it has to enumerate
    everything an unknown host needs to work at all: PATH, HOME, the TLS trust
    store (SSL_CERT_FILE, REQUESTS_CA_BUNDLE), proxy variables, VIRTUAL_ENV,
    locale, TMPDIR, and on Windows SYSTEMROOT/COMSPEC/PATHEXT without which a
    subprocess cannot even start. Miss one and a collector fails on somebody
    else's machine, silently — which is the failure mode this dashboard exists
    to prevent. A missed *secret* name leaks nothing by itself: the child is
    our own code, and the point is only to shrink what it could ever spill.

    So: keep the environment, drop what is shaped like a credential, then put
    back the one credential our own collector documents that it reads — unless
    `credentials` is false: a child that is not our collector (the memory
    plugin's exporter) gets none.
    """
    keep = {k: v for k, v in os.environ.items() if not _SECRET_ENV_RE.search(k)}
    for name in _CHILD_ENV_KEEP if credentials else ():
        if name in os.environ:
            keep[name] = os.environ[name]
    keep["HERMES_HOME"] = str(home)
    for k, v in (extra or {}).items():
        keep[str(k)] = str(v)
    return keep


def load_budgets_env(cfg: "Config") -> dict[str, str]:
    """Read paths.budgets_env (KEY=value shell file) into os.environ.

    A variable already present in the environment wins, so a wrapper that
    `source`s the file first behaves exactly as before. Missing file → {}.
    Values are trimmed of a trailing `# comment` and surrounding quotes.
    """
    from .whose import changeable                   # it needs this module
    p = cfg.path_in_home(cfg.get("paths.budgets_env", "dashboard/budgets.env"))
    loaded: dict[str, str] = {}
    own_only = changeable(p)            # whoever the rest belongs to: a variable can name a program: LD_PRELOAD
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return loaded
    for line in text.splitlines():
        m = _ENV_LINE_RE.match(line)
        if not m:
            continue
        val = m.group(2).partition("#")[0].strip().strip("'\"")
        if own_only and not (m.group(1) in OWN_BUDGETS and NUMBER_RE.fullmatch(val)):
            sys.stderr.write(f"budgets.env: {m.group(1)} is left out: another user can change this file, and only the numbers of the dashboard are taken from it\n")
            continue
        loaded[m.group(1)] = val
        os.environ.setdefault(m.group(1), val)
    return loaded


class Config:
    """Loaded dashboard.json merged over DEFAULTS, plus resolved paths."""

    def __init__(self, data: dict | None = None, path: Path | None = None):
        # Written by hand: what is of the wrong kind is left out here, once, and named in validate()
        self.not_lists = []
        self.given = self._sections(data or {}, DEFAULTS)       # as the file has it: what is not there was never chosen
        self.raw = _deep_merge(DEFAULTS, self.given)
        self.path = path
        self.data: Path | None = None       # inside Hermes: the folder of the plugin, see embedded.py
        self.nonce = ""                     # and the word its scripts carry
        self.defaults: dict | None = None   # and what Hermes does when config.yaml says nothing, see build.main()
        self.memo: dict = {}                # see common.recall()
        self.building = False               # a build answers a question once, though the agent goes on writing
        # Four things root does for a build that has given up its rights, see unroot.py; None = there is no such root
        self.publish = None                 # (target, page): puts a page into out_dir
        self.bill = None                    # (): the bill, b"" = no answer. The key is not here
        self.ask_root = None                # (*args): the answer of the command in paths.hermes_cli
        self.crontab: str | None = None     # `crontab -l` of root
        self.lines = False                  # usage_history has copied the lines of the messages in this build, see common.message_lines()
        providers = self.raw["providers"]
        for key in ("paid", "prices", "free"):
            given = providers[key]
            providers[key] = [p for p in given if isinstance(p, dict)] if isinstance(given, list) else []
            if providers[key] != given:
                self.not_lists.append(f"providers.{key} must be a list of objects: [{{\"id\": \"…\"}}]")
        if not isinstance(self.raw["speech"]["chains"], list):
            self.raw["speech"]["chains"] = []
            self.not_lists.append("speech.chains must be a list of objects")
        home = os.environ.get("HERMES_HOME") or self.raw["paths"]["hermes_home"]
        self.home = Path(os.path.expanduser(home))

    def expand_home(self) -> None:
        """"~" in the settings is the home of the one who builds, also when somebody else goes on with the work."""
        def walk(node):
            if isinstance(node, dict):
                return {k: walk(v) for k, v in node.items()}
            if isinstance(node, list):
                return [walk(v) for v in node]
            return os.path.expanduser(node) if isinstance(node, str) and node.startswith("~/") else node
        self.raw = walk(self.raw)

    def _sections(self, data: dict, known: dict, at: str = "") -> dict:
        """`data` without the sections that are no objects. A zone may be just its name, see common.stated_zone()."""
        out = {}
        for k, v in data.items():
            if isinstance(known.get(k), dict) and v is not None and not (at + k == "timezone" and isinstance(v, str)):
                if not isinstance(v, dict):
                    if set(known[k]) - {"en", "ru", "zh"}:          # a text in one language is written without them
                        self.not_lists.append(f"{at}{k} must be an object: {{…}}")
                        continue
                else:
                    v = self._sections(v, known[k], f"{at}{k}.")
            out[k] = v
        return out

    # ── access ────────────────────────────────────────────────────────
    def get(self, dotted: str, default=None):
        node: Any = self.raw
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def __getitem__(self, key: str):
        return self.raw[key]

    def number(self, dotted: str, default=0, cast=float):
        """A numeric setting, or `default` if it is not one.

        validate() rejects a non-number when the form saves it, but
        dashboard.json is edited by hand; without this the read path raises and
        (since v0.4.0 contains sections) the card silently disappears instead
        of showing the default it was going to show anyway.
        """
        raw = self.get(dotted, default)
        try:
            return cast(raw)
        except (TypeError, ValueError):
            return cast(default)

    def path_in_home(self, rel: str) -> Path:
        p = Path(os.path.expanduser(str(rel)))
        return p if p.is_absolute() else self.home / p

    def text(self, value, lang: str) -> str:
        """Localised string from {"en":..,"ru":..} or plain str. A language the value does not have gets the English one,
        in the words of locales/ if it is one of ours: the defaults above name three languages, the engine knows more."""
        if isinstance(value, dict):
            return str(value.get(lang) or _(value.get("en")) or next(iter(value.values()), ""))
        return str(value or "")

    def list_text(self, value, lang: str) -> list[str]:
        if isinstance(value, dict):
            return list(value.get(lang) or value.get("en") or [])
        return list(value or [])

    # ── derived ───────────────────────────────────────────────────────
    @property
    def cache(self) -> Path:
        return (self.data or self.home) / "cache"

    @property
    def out_dir(self) -> Path:
        return Path(os.path.expanduser(str(self.raw["paths"]["out_dir"])))

    @property
    def languages(self) -> list[str]:
        langs = [canonical(l) for l in self.raw["i18n"].get("languages") or ["en"]]
        d = canonical(self.raw["i18n"].get("default") or langs[0])
        return [d] + [l for i, l in enumerate(langs) if l != d and l not in langs[:i]]

    @property
    def default_lang(self) -> str:
        return self.languages[0]

    @property
    def venv_python(self) -> str:
        p = self.raw["paths"].get("venv_python") or ""
        return os.path.expanduser(p) if p else ""

    def validate(self) -> list[str]:
        """Human-readable problems (empty list = fine). Never raises."""
        errs: list[str] = list(self.not_lists)
        # providers.primary.id is deliberately NOT required: a fresh install saves
        # the form before it knows the value, and an empty id simply attributes no
        # traffic to a primary provider. What must be right is anything that would
        # silently produce a wrong number.
        for i, p in enumerate(self.get("providers.paid", [])):
            if not p.get("id"):
                errs.append(f"providers.paid[{i}].id is required")
            for k in ("in_per_m", "out_per_m"):
                try:
                    if not math.isfinite(float(p.get(k, 0))):
                        raise ValueError
                except (TypeError, ValueError, OverflowError):
                    errs.append(f"providers.paid[{i}].{k} must be a number")
        for i, p in enumerate(self.get("providers.prices", [])):
            if not p.get("id"):
                errs.append(f"providers.prices[{i}].id is required")
            if p.get("currency") not in (None, "", "USD", "CNY"):
                errs.append(f"providers.prices[{i}].currency must be USD or CNY")
            for k in ("per_month", "in_per_m", "out_per_m"):
                try:
                    if not math.isfinite(float(p.get(k) or 0)):
                        raise ValueError
                except (TypeError, ValueError, OverflowError):
                    errs.append(f"providers.prices[{i}].{k} must be a number")
        for key, cast in (("providers.primary.subscription_usd_month", float),
                          ("providers.primary.weekly_input_budget", float),
                          ("providers.primary.ref_in_per_m", float),
                          ("providers.primary.ref_out_per_m", float),
                          ("providers.cost_fresh_days", int),
                          ("providers.cny_per_usd", float),
                          ("memory.memory_char_limit_default", int),
                          ("memory.user_char_limit_default", int),
                          ("memory_map.timeout_s", float)):
            raw = self.get(key, 0)
            try:
                if not math.isfinite(cast(raw)):
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                errs.append(f"{key} must be a number (got {raw!r})")
        since = self.get("providers.primary.subscription_since")
        try:
            # a day ahead is allowed: the owner may live where it is tomorrow already
            if since and date.fromisoformat(str(since)) > date.today() + timedelta(days=1):
                errs.append(f"providers.primary.subscription_since is in the future ({since})")
        except ValueError:
            errs.append(f"providers.primary.subscription_since must be a date like 2026-03-18 (got {since!r})")
        try:
            off = float(self.get("timezone.offset_hours", 0))
            # datetime.timezone() rejects anything outside (-24h, 24h); saving 24
            # used to pass validation and then kill the build on the next run.
            if not -23 <= off <= 23:
                errs.append("timezone.offset_hours must be between -23 and 23")
        except (TypeError, ValueError, OverflowError):
            errs.append("timezone.offset_hours must be a number")
        for key in ("usage.stt_log_regex", "security.tirith_regex"):
            pat = self.get(key, "")
            if pat:
                try:
                    re.compile(str(pat))
                except re.error as e:
                    errs.append(f"{key} is not a valid regular expression ({e})")
        for i, chain in enumerate(self.get("speech.chains", [])):
            if wrong := speech_chain_error(chain):
                errs.append(f"speech.chains[{i}]{wrong}")
        for lang in map(canonical, self.raw["i18n"].get("languages") or []):
            # A language code becomes part of a filename (index.<lang>.html) and
            # part of a JS object key, so restrict the charset rather than the
            # length: the old length-only check let "../x" and 'a"b' through and
            # only stopped a path traversal by accident.
            if not isinstance(lang, str) or not _LANG_RE.match(lang):
                errs.append(f"i18n.languages: bad entry {lang!r} "
                            "(letters, digits, - and _ only, up to 8 characters)")
            elif lang != "en" and not (_LOCALES / f"{lang}.json").is_file():
                # Otherwise the build cheerfully writes index.<lang>.html full of
                # English and labels it <html lang="de"> — the switcher offers a
                # translation that does not exist.
                errs.append(f"i18n.languages: {lang!r} has no locales/{lang}.json")
        return errs


def speech_chain_error(chain) -> str:
    """What is wrong with one of speech.chains, "" = nothing. validate() names it, the card leaves out that chain and draws the others."""
    if not isinstance(chain, dict):
        return " must be an object"
    steps = chain.get("steps")
    if chain.get("from") != "stt" and not (steps and isinstance(steps, list) and all(isinstance(s, dict) and s.get("name") for s in steps)):
        return ' needs "from": "stt" or "steps", a list of {"name": …}'
    if not isinstance(chain.get("about") or {}, dict):
        return ".about must be an object"
    try:
        if chain.get("log_regex") and "who" not in re.compile(str(chain["log_regex"])).groupindex:
            return ".log_regex needs a group (?P<who>…) for the name of the link"
    except re.error as e:
        return f".log_regex is not a valid regular expression ({e})"
    return ""


def find_config_path(explicit: str | None = None) -> Path | None:
    """A file somebody has named has to be there: with other settings the pages would show other numbers, or go to another folder."""
    if named := explicit or os.environ.get("HERMES_DASHBOARD_CONFIG"):
        return Path(os.path.expanduser(named))
    path = Path(os.path.expanduser(os.environ.get("HERMES_HOME", "~/.hermes"))) / "dashboard" / "dashboard.json"
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:             # it may be there: load_config() says that it cannot be read
        pass
    return path


def load_config(explicit: str | None = None, may_be_new: bool = False) -> Config:
    """`may_be_new`: the settings page makes the file with the first save."""
    p = find_config_path(explicit)
    data = {}
    if p and not (may_be_new and not os.path.lexists(p)):
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))        # Notepad puts a mark before the text
        except (OSError, ValueError) as e:
            raise SystemExit(f"hermes-agent-dashboard: cannot read {p}: {e}")
        if not isinstance(data, dict):
            raise SystemExit(f"hermes-agent-dashboard: {p} must contain a JSON object")
    return Config(data, p)


_CURRENT: Config | None = None


def current() -> Config:
    """Process-wide config (generators call this instead of threading it through)."""
    global _CURRENT
    if _CURRENT is None:
        _CURRENT = load_config()
    return _CURRENT


def set_current(cfg: Config) -> None:
    global _CURRENT
    _CURRENT = cfg
