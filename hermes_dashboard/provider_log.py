"""When a model provider last refused to answer, and why: read from logs/errors.log, where Hermes writes every refusal.

The text of a line holds addresses and what the provider said, so nothing of it leaves this module but the time, a provider the
caller named himself, and one word of WHY. Only lines of the core's own modules in the core's own words count.
"""
from __future__ import annotations

import re

from .common import _RECORD, home, parse_ts, recall

FILES = ("errors.log.2", "errors.log.1", "errors.log")       # hermes_logging.py keeps no more
BILLING = re.compile(r"Profile \S+: \S+ via (\S+) refused for billing/credits ")
SIDE_CALL = re.compile(r"Auxiliary [^:]*: (payment error|rate limit|auth error) on (\S+) and ")
CODEX = "Codex provider quota exhausted"                    # the command, the gateway and cron each write it
CODEX_MODULES = ("hermes_cli.", "cli", "cron.", "gateway.")
WHY = {"402": "money", "429": "limit", "401": "key", "payment error": "money", "rate limit": "limit", "auth error": "key"}
# With 400, 403, 404 or 429 a provider may say that the account is empty or capped: the words of _BILLING_PATTERNS and _BILLING_ERROR_CODES in
# agent/error_classifier.py. Without "exceeded your current quota": Gemini says that of its limits per minute too.
_NO_MONEY = re.compile(r"insufficient[_ ](?:quota|credits|balance|funds)|credit[_ ]balance|credits (?:have been )?exhausted|balance_depleted|out of funds"
                       r"|payment required|can only afford|billing hard limit|hard billing limit|budget limit exceeded|spend_limit_exceeded|out of extra usage", re.I)


def _call_failed(said: str) -> tuple[str, str] | None:
    """A failed request: "API call failed (…) … provider=<id> … summary=HTTP <code>: <what the provider said>". Searched word by word:
    a pattern with gaps would go over a long broken line again and again."""
    _before, known, rest = said.partition(" provider=")
    who, _space, rest = rest.partition(" ")
    _before, answered, summary = rest.partition(" summary=HTTP ")
    if not (known and answered):
        return None
    code = summary[:3]
    why = "money" if code in ("400", "403", "404", "429") and _NO_MONEY.search(summary[:2000]) else WHY.get(code)
    return (who, why) if why else None


def why(text: str) -> str:
    """The same words for an answer some plugin has written down by itself, "HTTP 429 insufficient_quota"; "" = it does not say."""
    code = re.search(r"\bHTTP (\d{3})\b", text)
    return "" if not code else "money" if _NO_MONEY.search(text[:2000]) else WHY.get(code[1], "")


def _refusal(module: str, said: str) -> tuple[str, str] | None:
    """(provider in the words of Hermes, "money" | "limit" | "key")."""
    if module == "agent.conversation_loop":
        return _call_failed(said) if said.startswith("API call failed (") else None
    if module == "agent.chat_completion_helpers":
        m = BILLING.match(said)
        return (m[1], "money") if m else None
    if module == "agent.auxiliary_client":
        m = SIDE_CALL.match(said)
        return (m[2], WHY[m[1]]) if m else None
    return ("openai-codex", "limit") if module.startswith(CODEX_MODULES) and CODEX in said else None


def _read() -> dict:
    last = {}
    for name in FILES:
        try:
            with (home() / "logs" / name).open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    m = _RECORD.match(line)
                    found = _refusal(m.group(3), line[m.end():]) if m else None
                    at = parse_ts(m.group(1)) if found else None
                    if at is None:
                        continue
                    at += int(line[len(m.group(1)) + 1:][:3]) / 1000        # an answer may be in the same second
                    who = found[0].lower()
                    if at >= last.get(who, (0, ""))[0]:
                        last[who] = (at, found[1])
        except OSError:         # not there, or moved on to the next name a moment ago
            continue
    return last


def last_refusal(names: list[str], since: float) -> tuple[float, str] | None:
    """(when, "money" | "limit" | "key") of the provider Hermes knows by one of `names`; None = no refusal in the log since then."""
    last = recall(("refusals",), _read)
    return max((last[n] for n in names if n in last and last[n][0] >= since), default=None)
