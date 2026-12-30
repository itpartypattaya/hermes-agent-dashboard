"""«Routing and fallback policy»: what a reserve costs per million tokens, instead of the word "usage".

The price is the owner's own where he has set one, else that of the list Hermes keeps (models_dev_cache.json, agent/models_dev.py v1.1.2).
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from hermes_dashboard import gen_banner, i18n
from test_other_setups import SetupCase, text

CHAIN = ("model:\n  default: gpt-5.6-terra\n  provider: openai-codex\nfallback_providers:\n- provider: anthropic\n  model: claude-opus-5.6\n"
         "- provider: gemini\n  model: gemini-helium\n")
LIST = {"anthropic": {"id": "anthropic", "models": {"claude-opus-5-6": {"id": "claude-opus-5-6", "cost": {"input": 4, "output": 20, "cache_read": 0.2}}}},
        "google": {"id": "google", "models": {"gemini-helium": {"cost": {"input": 1.5, "output": 7.5}}, "gemini-free": {"cost": {"input": 0, "output": 0}},
                                              "gemini-odd": {"cost": {"input": "1", "output": None}}, "gemini-bare": {}}},
        "openrouter": {"id": "openrouter", "models": {"a/b": {"cost": {"input": 0.075, "output": 0.3}}, "a/opus-4.6": {"cost": {"input": 5, "output": 25}},
                                                      "openrouter/auto": {"cost": {"input": -1000000, "output": -1000000}}}}}


class ThePriceOfAReserve(SetupCase):
    def setUp(self):
        super().setUp()
        self.tables()
        self.yaml(CHAIN)
        self.prices(LIST)

    def prices(self, data):
        (self.home / "models_dev_cache.json").write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        self.cfg.memo = {}

    def row(self, model: str) -> str:
        card = gen_banner.chain_card(self.cfg, gen_banner.state())
        return next(text(part) for part in card.split('<div class="lnk')[1:] if model in part.split('class="d"')[0])

    def reserve(self, provider: str, model: str, more: str = "") -> str:
        self.yaml(f"model:\n  default: gpt-5.6-terra\n  provider: openai-codex\nfallback_providers:\n- provider: {provider}\n  model: {model}\n{more}")
        self.cfg.memo = {}
        return self.row(model.rpartition("/")[2])

    def test_both_prices_and_what_they_are_for(self):
        """config.yaml may write claude-opus-5.6 where the list has claude-opus-5-6."""
        self.assertIn("$4.00 / $20.00 input / output, per 1M tokens", self.row("claude-opus-5.6"))
        self.assertIn("$1.50 / $7.50", self.row("gemini-helium"))

    def test_a_price_below_a_cent_is_not_rounded_away(self):
        self.assertIn("$0.075 / $0.30", self.reserve("openrouter", "a/b"))

    def test_a_name_with_a_dot_and_a_price_that_varies(self):
        """OpenRouter writes the version with a dot, and "-1 a token" where the price depends on the model it picks."""
        self.assertIn("$5.00 / $25.00", self.reserve("openrouter", "a/opus-4.6"))
        self.assertNotIn("$", self.reserve("openrouter", "openrouter/auto"))

    def test_the_owner_knows_better_than_the_list(self):
        self.use({"providers": {"prices": [{"id": "anthropic", "in_per_m": 3, "out_per_m": 9}]}})
        self.assertIn("$3.00 / $9.00", self.row("claude-opus-5.6"))

    def test_half_a_tariff_is_not_filled_up_with_zero(self):
        self.use({"providers": {"prices": [{"id": "anthropic", "in_per_m": 3}]}})
        self.assertIn("$3.00 / —", self.row("claude-opus-5.6"))

    def test_a_model_without_a_price_says_how_it_is_paid(self):
        for model in ("gemini-free", "gemini-odd", "gemini-bare", "gemini-unheard-of"):
            row = self.reserve("gemini", model)
            self.assertIn("usage", row, model)
            self.assertNotIn("$", row, model)

    def test_another_address_has_another_price(self):
        self.assertNotIn("$", self.reserve("anthropic", "claude-opus-5-6", "  base_url: https://proxy.example.com/v1\n"))
        for url in ("https://api.anthropic.com:8443", "http://api.anthropic.com", "https://api.anthropic.com:x"):
            self.assertNotIn("$", self.reserve("anthropic", "claude-opus-5-6", f"  base_url: {url}\n"), url)
        self.assertIn("$4.00", self.reserve("anthropic", "claude-opus-5-6", "  base_url: https://api.anthropic.com\n"))

    def test_a_list_that_is_missing_or_cut_short(self):
        for data in ('{"anthropic": {"models": {"claude-op', "[]", '{"anthropic": [], "google": {"models": 3}}', ""):
            self.prices(data)
            self.assertIn("usage", self.row("claude-opus-5.6"), data)
        (self.home / "models_dev_cache.json").unlink()
        self.cfg.memo = {}
        self.assertIn("usage", self.row("claude-opus-5.6"))

    def test_a_main_model_paid_by_the_token(self):
        self.yaml("model:\n  default: claude-opus-5-6\n  provider: anthropic\n")
        self.use({"providers": {"primary": {"billing": "usage"}}})
        self.assertIn("$4.00 / $20.00", self.row("claude-opus-5-6"))

    def test_the_words_in_russian(self):
        i18n.set_lang("ru")
        row = self.row("claude-opus-5.6")
        self.assertIn("за 1M токенов", row)
        self.assertIsNone(re.search(r"input|output|usage", row))


if __name__ == "__main__":
    unittest.main()
