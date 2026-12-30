"""«Keys and balances»: what the page can say about a provider that never tells how much is left.

Hermes itself keeps enough for that: what every provider was used for, when it last answered, and in its log why it
last refused. The lines of the log here are those of the core (agent/chat_completion_helpers.py, agent/turn_recovery.py,
agent/auxiliary_client.py, hermes_cli/auth_codex.py, v1.1.2).
"""
from __future__ import annotations

import contextlib
import io
import re
import subprocess
import sys
import time
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import hermes_words as hw
from hermes_dashboard import gen_usage, i18n
from test_other_setups import text
from test_provider_status import DAY, HOUR, StatusCase, stamp

BILLING = ("WARNING [20261225_1] agent.chat_completion_helpers: Profile default: {m} via {p} refused for billing/credits — using fallback x via y. "
           "Top up credits, or run `hermes model` to pick a model this account can use.")
CALL = ("WARNING [20261225_1] agent.conversation_loop: API call failed (attempt 1/3) error_type=RateLimitError thread=hermes-gateway_3:14 "
        "provider={p} base_url=https://example.com model=m summary=HTTP {code}: {said}")
SIDE = ("WARNING agent.auxiliary_client: Auxiliary title_generation: {why} on {p} and all fallbacks exhausted "
        "(fallback_chain + main agent model). Raising the primary error.")
CODEX = ("WARNING hermes_cli.runtime_provider: Primary provider rate-limited (429) (Codex provider quota exhausted (429); retry after 146s. "
         "Credentials are still valid.). Falling back to gemini/gemini-2.5-flash")


class BalanceCase(StatusCase):
    def setUp(self):
        super().setUp()
        self.hermes({"openai_codex": [""], "openrouter": [""], "gemini": [""]},
                    codex=(0, hw.usage(windows=[("Session", 40.0, self.now + HOUR)]), ""))
        self.collect()

    def log(self, *lines, name="errors.log"):
        """(seconds ago, the line after its time)"""
        (self.home / "logs").mkdir(exist_ok=True)
        (self.home / "logs" / name).write_text("".join(
            f"{datetime.fromtimestamp(self.now - ago):%Y-%m-%d %H:%M:%S},123 {line}\n" for ago, line in lines), encoding="utf-8")

    def row(self, name: str) -> str:
        """The part of the card about one provider; self.pip is the colour of its dot."""
        rows = gen_usage.balance_card().split('<div class="algo">')[0].split('<div class="lnk')[1:]
        row = next(part for part in rows if f'<div class="n">{name}</div>' in part)
        self.pip = re.search(r'class="pip (\w+)"', row)[1]
        return text(row.partition(">")[2])


class WhatWasSpent(BalanceCase):
    def test_a_provider_that_tells_nothing_has_its_spending(self):
        self.answer("gemini", "gemini-2.5-flash", cost=0.25, ago=2 * DAY)
        self.answer("gemini", "gemini-2.5-flash", cost=1.5, ago=20 * DAY)
        row = self.row("Gemini")
        self.assertIn("≈ $0.25 in 7 days", row)
        self.assertIn("≈ $1.75 in 30 days", row)
        self.assertIn("is an estimate", text(gen_usage.balance_card()))

    def test_every_model_of_the_provider_counts_once(self):
        """The reserve in config.yaml names one model; pictures and titles may go to another one with the same key."""
        self.answer("gemini", "gemini-2.5-flash", cost=0.25)
        self.answer("gemini", "gemini-9-pro", cost=1.0)
        self.assertIn("≈ $1.25 in 7 days", self.row("Gemini"))

    def test_a_subscription_is_counted_in_requests_not_in_dollars(self):
        self.answer("openai-codex", "gpt-5.6-terra", cost=0.0, status="included", calls=1200, ago=DAY)
        row = self.row("Codex")
        self.assertIn(f"{text(gen_usage.num(1200))} requests in 30 days {text(gen_usage.num(1200))} in 7 days", row)
        self.assertNotIn("$", row)

    def test_a_subscription_of_several_conversations(self):
        for _n in range(3):
            self.answer("openai-codex", "gpt-5.6-terra", cost=0.0, status="included")
        self.assertIn("inside the subscription", self.row("Codex"))

    def test_a_subscription_the_owner_named_costs_nothing_per_token(self):
        """Hermes may put a price on such tokens; the card of the main model does not, and the two stand side by side."""
        self.yaml("model:\n  default: claude-opus-5\n  provider: anthropic\nfallback_providers:\n- provider: gemini\n  model: gemini-2.5-flash\n")
        self.use({"providers": {"primary": {"id": "anthropic", "billing": "subscription"}}})
        self.collect()
        self.answer("anthropic", "claude-opus-5", cost=7.5, calls=5)
        row = self.row("Anthropic")
        self.assertIn("5 requests in 30 days", row)
        self.assertIn("inside the subscription", row)
        self.assertNotIn("$", row)

    def test_without_a_price_it_is_not_zero_dollars(self):
        self.answer("gemini", "gemini-2.5-flash", calls=3)
        row = self.row("Gemini")
        self.assertNotIn("$0", row)
        self.assertRegex(row, r"no price.* 3 requests in 30 days")

    def test_requests_without_a_price_beside_the_money(self):
        self.answer("gemini", "gemini-2.5-flash", cost=0.25)
        self.answer("gemini", "gemini-9-pro", calls=4)
        row = self.row("Gemini")
        self.assertIn("$0.25", row)
        self.assertIn("Requests without a price, not in the money: 4", row)

    def test_the_real_bill_goes_before_the_estimate(self):
        import json
        (self.home / "cache" / "bill.json").write_text(json.dumps({
            "source": "admin_api", "usd_30d": 9.1, "usd_7d": 2.2, "data_through": f"{datetime.fromtimestamp(self.now):%Y-%m-%d}",
            "data_age_days": 0}), encoding="utf-8")
        self.use({"providers": {"paid": [{"id": "gemini", "label": "Gemini", "model_like": "%flash", "cost_cache": "cache/bill.json"}]}})
        self.answer("gemini", "gemini-2.5-flash", cost=0.25)
        self.answer("gemini", "gemini-9-pro", cost=1.0)         # the bill is of the whole account, this is in it
        row = self.row("Gemini")
        self.assertIn("$2.20 in 7 days", row)
        self.assertIn("$9.10 in 30 days", row)
        self.assertIn("real $", row)
        self.assertNotIn("≈", row)

    def test_a_provider_that_is_the_main_model_and_a_reserve(self):
        """Two entries of the settings may cover one call; the key was charged once."""
        self.yaml("model:\n  default: gemini-9-pro\n  provider: gemini\n")
        self.answer("gemini", "gemini-9-flash", cost=1.25)
        for reserve in ({"id": "gemini", "model_like": "%flash"}, {"id": "gemini", "label": "Gemini API"}):
            self.use({"providers": {"primary": {"id": "gemini", "billing": "usage"}, "paid": [reserve, {"id": "openrouter"}]}})
            self.collect()
            self.assertIn("≈ $1.25 in 30 days", self.row("Gemini"), reserve)

    def test_a_free_key_costs_nothing(self):
        """Hermes prices a call by its model and cannot know that nobody is billed for this key."""
        self.use({"providers": {"primary": {"id": "openai-codex"}, "free": [{"id": "gemini", "model": "gemini-9-flash"}]}})
        self.collect()
        self.answer("gemini", "gemini-9-flash", cost=1.25)
        row = self.row("Gemini")
        self.assertNotIn("$", row)
        self.assertIn("1 requests in 30 days", row)

    def test_the_tariff_of_the_owner_is_for_every_model_of_the_provider(self):
        self.use({"providers": {"paid": [{"id": "gemini", "model_like": "%flash"}], "prices": [{"id": "gemini", "in_per_m": 2, "out_per_m": 5}]}})
        self.answer("gemini", "gemini-9-pro", i=1_000_000, o=100_000)
        self.assertIn("≈ $2.50 in 30 days", self.row("Gemini"))

    def test_a_tariff_without_tokens_is_no_price(self):
        """Hermes books a call whose answer named no tokens: what it cost is not known."""
        self.use({"providers": {"paid": [{"id": "gemini", "in_per_m": 2, "out_per_m": 5}]}})
        self.answer("gemini", "gemini-9-pro", i=0, o=0)
        row = self.row("Gemini")
        self.assertNotIn("$0", row)
        self.assertIn("no price", row)

    def test_answers_without_tokens_beside_those_with(self):
        """A tariff prices the tokens; an answer that named none is not in the money, whatever stands next to it."""
        self.answer("gemini", "gemini-9-pro", i=1_000_000, o=0)
        self.answer("gemini", "gemini-9-pro", i=0, o=0, calls=4)
        for providers in ({"paid": [{"id": "gemini", "in_per_m": 2, "out_per_m": 5}]},
                          {"paid": [{"id": "gemini", "model_like": "%flash"}], "prices": [{"id": "gemini", "in_per_m": 2, "out_per_m": 5}]}):
            with self.subTest(providers):
                self.use({"providers": providers})
                row = self.row("Gemini")
                self.assertIn("≈ $2.00 in 30 days", row)
                self.assertIn("Requests without a price, not in the money: 4", row)

    def test_an_estimate_of_one_period_beside_the_bill_of_the_other_is_explained(self):
        import json
        (self.home / "cache" / "bill.json").write_text(json.dumps({
            "source": "admin_api", "usd_30d": 9.1, "data_through": f"{datetime.fromtimestamp(self.now):%Y-%m-%d}", "data_age_days": 0}), encoding="utf-8")
        self.use({"providers": {"paid": [{"id": "gemini", "cost_cache": "cache/bill.json"}]}})
        self.answer("gemini", "gemini-2.5-flash", cost=0.25)
        self.assertIn("≈ $0.25 in 7 days", self.row("Gemini"))
        self.assertIn("is an estimate", text(gen_usage.balance_card()))

    def test_an_old_database(self):
        """It has no count of requests and no time of the last answer: neither is made up."""
        self.db("DROP TABLE session_model_usage", "DROP TABLE sessions",
                "CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, model TEXT, started_at REAL, input_tokens INTEGER, output_tokens INTEGER, billing_provider TEXT)",
                ("INSERT INTO sessions VALUES ('a', 'telegram', 'gemini-2.5-flash', ?, 10, 10, 'gemini')", (self.now - 2 * DAY,)))
        self.log((DAY, BILLING.format(m="m", p="gemini")))
        row = self.row("Gemini")
        self.assertIn("— requests in 30 days", row)
        self.assertIn("Refused", row)
        for made_up in ("Last answer", "no answer since", "has answered since"):
            self.assertNotIn(made_up, row)

    def test_nobody_asked_it(self):
        self.answer("openai-codex", "gpt-5.6-terra", cost=0.0, status="included")
        self.assertIn("0 requests in 30 days", self.row("Gemini"))
        self.assertNotIn("$0", self.row("Gemini"))


class TheLastAnswerAndTheLastRefusal(BalanceCase):
    def test_no_money_and_no_answer_since(self):
        """The key is in order for Hermes, and still nobody can count on it: that must not look like "all is well"."""
        self.answer("gemini", "gemini-2.5-flash", cost=0.25, ago=5 * DAY)
        self.log((2 * DAY, BILLING.format(m="gemini-2.5-flash", p="gemini")))
        row = self.row("Gemini")
        self.assertIn("Last answer " + stamp(self.now - 5 * DAY), row)
        self.assertIn("Refused " + self.here(2 * DAY) + ": no money or credits, or a spending limit is reached", row)
        self.assertIn("no answer since", row)
        self.assertEqual(self.pip, "warn")

    def test_it_answers_again(self):
        self.answer("gemini", "gemini-2.5-flash", cost=0.25, ago=DAY)
        self.log((2 * DAY, BILLING.format(m="gemini-2.5-flash", p="gemini")))
        row = self.row("Gemini")
        self.assertIn("has answered since", row)
        self.assertEqual(self.pip, "ok")

    def here(self, ago: float) -> str:
        return stamp(self.now - ago)

    def test_every_way_hermes_writes_a_refusal(self):
        limit, money, key = "too many requests or the quota is used up", "no money or credits, or a spending limit is reached", "the key was not accepted"
        for line, name, why in (
                (CODEX, "Codex", limit), (CALL.format(p="gemini", code=429, said="slow down"), "Gemini", limit),
                (CALL.format(p="gemini", code=402, said="payment"), "Gemini", money),
                (CALL.format(p="openrouter", code=429, said="insufficient_quota"), "OpenRouter", money),
                (CALL.format(p="gemini", code=400, said="Your credit balance is too low to access the API"), "Gemini", money),
                (CALL.format(p="gemini", code=401, said="bad key"), "Gemini", key),
                (SIDE.format(p="gemini", why="rate limit"), "Gemini", limit), (SIDE.format(p="gemini", why="payment error"), "Gemini", money),
                (SIDE.format(p="gemini", why="auth error"), "Gemini", key)):
            with self.subTest(line=line):
                self.log((HOUR, line))
                self.cfg.memo = {}
                self.assertIn(why, self.row(name))

    def test_a_reserve_named_by_another_name(self):
        """config.yaml may say google, and so does the log; state.db and the page say gemini."""
        self.yaml("model:\n  default: gpt-5.6-terra\n  provider: openai-codex\nfallback_providers:\n- provider: google\n  model: gemini-2.5-flash\n")
        self.log((HOUR, BILLING.format(m="m", p="google")))
        self.assertIn("Refused", self.row("Gemini"))

    def test_a_limit_on_spending_is_about_money(self):
        for code, said in ((403, "Budget limit exceeded (monthly limit)"), (429, "insufficient credits"), (429, "project_spend_limit_exceeded")):
            self.log((HOUR, CALL.format(p="gemini", code=code, said=said)))
            self.cfg.memo = {}
            self.assertIn("a spending limit is reached", self.row("Gemini"), said)
        self.log((HOUR, CALL.format(p="gemini", code=429, said="You exceeded your current quota, please check your plan and billing details")))
        self.cfg.memo = {}
        self.assertIn("too many requests", self.row("Gemini"), "Gemini says this of its limits per minute too")

    def test_a_refusal_in_the_same_second_as_the_answer(self):
        self.now = int(self.now) + 0.123          # log() writes ,123
        self.answer("gemini", "gemini-2.5-flash", cost=0.1, ago=HOUR + 0.1)
        self.log((HOUR, BILLING.format(m="m", p="gemini")))
        self.assertIn("no answer since", self.row("Gemini"))

    def test_the_only_refusal_is_in_an_older_file(self):
        self.log((3 * DAY, CALL.format(p="gemini", code=401, said="bad key")), name="errors.log.2")
        self.log((HOUR, "WARNING tools.web: nothing"))
        self.assertIn("not accepted", self.row("Gemini"))

    def test_a_long_broken_line_does_not_hold_the_build(self):
        self.log((HOUR, "WARNING agent.conversation_loop: API call failed (attempt 1/3)" + " provider=p" * 40_000))
        t = time.perf_counter()
        self.row("Gemini")
        self.assertLess(time.perf_counter() - t, 5)

    def test_the_last_one_counts_over_all_files_of_the_log(self):
        self.log((3 * DAY, CALL.format(p="gemini", code=401, said="bad key")), name="errors.log.1")
        self.log((9 * HOUR, CALL.format(p="gemini", code=429, said="slow")), (8 * HOUR, BILLING.format(m="m", p="gemini")))
        row = self.row("Gemini")
        self.assertIn(self.here(8 * HOUR), row)
        self.assertNotIn("not accepted", row)

    def test_what_is_no_refusal_of_this_provider(self):
        self.log((HOUR, CALL.format(p="gemini", code=500, said="server error")), (HOUR, BILLING.format(m="m", p="somebody-else")),
                 (HOUR, CALL.format(p="gemini", code=429, said="slow").replace("agent.conversation_loop", "hermes_plugins.relay")),
                 (40 * DAY, BILLING.format(m="m", p="gemini")))
        self.assertNotIn("Refused", self.row("Gemini"))

    def test_nothing_of_the_text_of_the_log_gets_out(self):
        self.log((HOUR, CALL.format(p="gemini", code=429, said="SECRETWORD <b>sk-live</b>")))
        card = gen_usage.balance_card()
        self.assertIn("Refused", text(card))
        for word in ("SECRETWORD", "sk-live", "example.com", "hermes-gateway"):
            self.assertNotIn(word, card)

    def test_a_log_cut_in_the_middle_or_in_another_encoding(self):
        self.log((HOUR, BILLING.format(m="m", p="gemini")))
        with (self.home / "logs" / "errors.log").open("ab") as fh:
            fh.write("2026-12-25 15:0".encode() + b"\n\xff\xfe\x00 broken\n" + b"2026-12-25 15:02:50,1")
        self.assertIn("Refused", self.row("Gemini"))


class WhatIsLeftAndWhere(BalanceCase):
    def test_the_main_model_shows_its_windows_itself(self):
        row = self.row("Codex")
        self.assertIn("60% free", row)
        self.assertIn("resets " + stamp(self.now + HOUR), row)
        self.assertIn("main model", row)

    def test_who_does_not_tell_has_a_place_to_look(self):
        self.assertRegex(text(gen_usage.balance_card()), r"Gemini \(aistudio\.google\.com\): the provider does not tell Hermes")

    def test_a_key_that_rests_or_was_rejected(self):
        self.hermes({"openai_codex": [""], "openrouter": [hw.REJECTED], "gemini": [hw.LIMIT.format(left="8h 43m")]})
        self.collect()
        self.assertIn("the key was rejected", self.row("OpenRouter"))
        self.assertEqual(self.pip, "bad")
        self.assertIn("paused until", self.row("Gemini"))
        self.assertEqual(self.pip, "warn")

    def test_a_key_nobody_has_heard_of_is_not_green(self):
        self.hermes({"openai_codex": [""]})
        self.collect()
        self.assertIn("the state of the key is not known", self.row("Gemini"))
        self.assertEqual(self.pip, "off")

    def test_a_window_that_has_begun_anew_is_not_shown_as_used(self):
        self.hermes({"openai_codex": [""]}, codex=(0, hw.usage(windows=[("Session", 99.0, self.now - 60)], at=self.now - HOUR), ""))
        self.collect()
        self.assertNotIn("1% free", self.row("Codex"))

    def test_what_breaks_the_card_costs_only_the_card(self):
        self.answer("gemini", "gemini-2.5-flash", cost=0.25)
        self.db("UPDATE session_model_usage SET last_seen = last_seen * 1e6")
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            usage, analytics = gen_usage.build()
        self.assertIn("keys and balances", log.getvalue())
        self.assertIn('id="balance"', usage)
        self.assertIn("could not be counted", text(usage))
        self.assertIn("Primary model", text(usage))
        self.assertTrue(analytics)

    def test_the_mirrored_page(self):
        self.answer("gemini", "gemini-2.5-flash", cost=0.25)
        i18n.set_lang("ar")
        card = gen_usage.balance_card()
        self.assertEqual(card.count("<div"), card.count("</div>"))
        self.assertIn("0.25", text(card))
        self.assertNotIn("in reserve", text(card))

    def test_the_words_in_every_language(self):
        self.answer("gemini", "gemini-2.5-flash", cost=0.25, ago=5 * DAY)
        self.answer("openai-codex", "gpt-5.6-terra", cost=0.0, status="included")
        self.log((HOUR, BILLING.format(m="m", p="gemini")), (HOUR, CODEX))
        for lang in ("ru", "zh"):
            i18n.set_lang(lang)
            card = re.sub(r"Codex|OpenRouter|Gemini|Hermes|state\.db|logs/errors\.log|aistudio\.google\.com", "", text(gen_usage.balance_card()))
            self.assertEqual(re.findall(r"[A-Za-z]{2,}", card), [], lang)


class ImportTests(unittest.TestCase):
    def test_every_module_can_be_the_first(self):
        """The build, the settings page and the collectors each begin with another module: a ring of imports breaks only some of them."""
        code = ("import importlib, sys\nfor name in sys.argv[1:]:\n"
                "    for m in [m for m in sys.modules if m.startswith('hermes_dashboard')]: del sys.modules[m]\n"
                "    importlib.import_module('hermes_dashboard.' + name)\n")
        names = sorted(p.stem for p in (ROOT / "hermes_dashboard").glob("*.py") if p.stem != "__init__")
        r = subprocess.run([sys.executable, "-c", code, *names], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr[-600:])


if __name__ == "__main__":
    unittest.main()
