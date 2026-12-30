"""What a model costs per million tokens, from the price list Hermes keeps of models.dev (models_dev_cache.json in its home).

It is a list of public prices, without anything of the owner; Hermes renews it by itself. Only providers that bill by this list at
their own address are looked up: another endpoint may serve the same model at another price.
"""
from __future__ import annotations

import math
from urllib.parse import urlsplit

from .common import _model_key, home, read_json, recall

FILE = "models_dev_cache.json"
# id in state.db -> (id in the list, the address its prices are for). After _MODELS_DEV_DIRECT_HOSTS in agent/usage_pricing.py, and OpenRouter.
PROVIDERS = {"anthropic": ("anthropic", "anthropic.com"), "openai-api": ("openai", "openai.com"), "gemini": ("google", "googleapis.com"),
             "xai": ("xai", "x.ai"), "deepseek": ("deepseek", "deepseek.com"), "xiaomi": ("xiaomi", "xiaomimimo.com"),
             "openrouter": ("openrouter", "openrouter.ai")}


def _usd(value) -> float | None:
    good = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
    return float(value) if good else None


def _read() -> dict:
    """{(provider, model): (input, output)} of the providers above."""
    data, out = read_json(home() / FILE), {}
    for pid, (listed, _site) in PROVIDERS.items():
        entry = data.get(listed) if isinstance(data, dict) else None
        models = entry.get("models") if isinstance(entry, dict) else None
        for name, model in models.items() if isinstance(models, dict) else ():
            cost = model.get("cost") if isinstance(model, dict) else None
            pair = (_usd(cost.get("input")), _usd(cost.get("output"))) if isinstance(cost, dict) else (None, None)
            if None not in pair and any(pair):          # two zeros are a plan or a gap in the list, not a price
                out[pid, _model_key(name)] = pair
    return out


def _is_at(url: str, site: str) -> bool:
    try:
        at = urlsplit(url)
        return at.scheme == "https" and at.port in (None, 443) and ("." + (at.hostname or "")).endswith("." + site)
    except ValueError:              # a typo in the port
        return False


def price(pid: str, model: str, url: str = "") -> tuple[float, float] | None:
    """($ per million input tokens, the same for output) of a request of ordinary length, None = not in the list."""
    if pid not in PROVIDERS:
        return None
    if url and not _is_at(url, PROVIDERS[pid][1]):
        return None
    name = _model_key(model)
    listed = recall(("price list",), _read)
    return listed.get((pid, name)) or (listed.get((pid, name.rpartition("/")[2])) if pid != "openrouter" else None)
