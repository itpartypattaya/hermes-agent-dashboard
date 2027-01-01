"""What the page claims about the agent has to be what the agent does.

Each case is a claim that was false on a working installation: the model said to answer now was not the one that
answered last, working plugins were shown as switched off, a cloud browser as the one in use, a memory asked sixty
times as asked three times, and schedules as cron code nobody but a developer reads.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]

import hermes_words as hw
from test_other_setups import DAY, HOUR, SetupCase, text  # noqa: E402

from hermes_dashboard import build, gen_banner, gen_config, gen_connectors, gen_cron, gen_security, history, i18n  # noqa: E402


class WhoAnswers(SetupCase):
    SETTINGS = {"providers": {
        "primary": {"id": "openai-codex", "label": "Codex", "billing": "subscription"},
        "paid": [{"id": "openai-api", "label": "Terra", "in_per_m": 1, "out_per_m": 5, "rank": 1},
                 {"id": "anthropic", "label": "Sonnet", "in_per_m": 2, "out_per_m": 10, "rank": 2}],
        "free": [{"id": "gemini", "model": "gemini-2.5-flash", "label": "Free key"}]}}

    def setUp(self):
        super().setUp()
        self.yaml("model:\n  default: gpt-5.6-terra\n  provider: openai-codex\nfallback_providers:\n- provider: openai-api\n"
                  "  model: gpt-6.1-terra\n- provider: anthropic\n  model: claude-sonnet-5\n- provider: gemini\n  model: gemini-2.5-flash\n")
        self.use(self.SETTINGS)
        self.tables()
        hw.keys(self.home, openai_codex=[hw.LIMIT.format(left="1d 0h")])

    def shown(self) -> tuple[str, str]:
        return text(gen_banner.build()), text(gen_banner.chain_card(self.cfg, gen_banner.state()))

    def test_the_second_reserve_answered_because_the_first_refused(self):
        """OpenAI said "no money", Claude answered; half a day later the page still has to name Claude."""
        self.answer("openai-api", "gpt-6.1-terra", 0.1, ago=11 * HOUR)
        self.answer("anthropic", "claude-sonnet-5", 0.1, ago=10 * HOUR)
        banner, chain = self.shown()
        self.assertIn("the paid fallback (Sonnet)", banner)
        self.assertRegex(chain, r"Sonnet usage-billed API · answered last")
        self.assertNotIn("answering now", chain, "nobody has asked for ten hours")
        self.assertNotRegex(chain, r"Terra usage-billed API ·")

    def test_the_banner_names_it_an_hour_later_too(self):
        self.answer("anthropic", "claude-sonnet-5", 0.1, ago=HOUR)
        banner, chain = self.shown()
        self.assertIn("(Sonnet)", banner)
        self.assertRegex(chain, r"Sonnet usage-billed API · answering now")

    def test_nobody_has_answered_since_the_quota_ran_out(self):
        """An outage of last month says nothing about this one: the first of the chain is next, and it is not "now"."""
        self.answer("anthropic", "claude-sonnet-5", 0.1, ago=5 * DAY)
        self.answer("openai-codex", "gpt-5.6-terra", 0.0, status="included", ago=2 * HOUR)
        banner, chain = self.shown()
        self.assertIn("(Terra)", banner)
        self.assertRegex(chain, r"Terra usage-billed API · next in line")
        self.assertNotIn("answering now", chain)

    def test_a_free_reserve_is_not_called_paid(self):
        self.answer("gemini", "gemini-2.5-flash", 0.0, ago=HOUR)
        banner, _chain = self.shown()
        self.assertIn("(Free key)", banner)
        self.assertNotRegex(banner, "(?i)paid")


class CapabilityMap(SetupCase):
    def cards(self, build_section, y: dict) -> dict:
        return {c["nm"]: c for c in build_section(self.cfg, y, "en")}

    def plugin(self, path: str, manifest: str = "plugin.yaml", body: str = ""):
        folder = self.home / "plugins" / path
        folder.mkdir(parents=True, exist_ok=True)
        (folder / manifest).write_text(body or f"name: {folder.name}\n", encoding="utf-8")

    def test_the_memory_plugin_in_use_is_not_shown_as_off(self):
        """Hermes switches it on with memory.provider, not in plugins.enabled."""
        self.yaml("memory:\n  provider: holographic\n")
        self.plugin("holographic")
        (self.home / "plugins" / "holographic" / "__init__.py").write_text("class Holographic(MemoryProvider): ...\n", encoding="utf-8")
        self.plugin("spare")
        y = {"memory": {"provider": "holographic"}, "plugins": {"enabled": ["other"]}}
        cards = self.cards(gen_connectors.build_plugins, y)
        self.assertEqual((cards["holographic"]["status"], cards["spare"]["status"]), ("on", "off"))
        self.yaml("memory:\n  provider: ''\n")
        self.assertEqual(self.cards(gen_connectors.build_plugins, {"plugins": {"enabled": ["other"]}})["holographic"]["status"], "off")

    def test_a_plugin_inside_a_category_is_a_plugin(self):
        """plugins/image_gen/mine is enabled as image_gen/mine; the folder around it is not a plugin at all."""
        self.plugin("image_gen/mine", body="name: mine\ndescription: Draws pictures.\n")
        self.plugin("image_gen/other")
        self.plugin("flat")
        cards = self.cards(gen_connectors.build_plugins, {"plugins": {"enabled": ["image_gen/mine", "flat"]}})
        self.assertEqual({n: c["status"] for n, c in cards.items()}, {"flat": "on", "image_gen/mine": "on", "image_gen/other": "off"})
        self.assertEqual(cards["image_gen/mine"]["ds"], "Draws pictures.")

    def test_the_words_of_plugin_json(self):
        self.plugin("reader", "plugin.json", json.dumps({"name": "reader", "description": "Reads public posts. And more."}))
        self.plugin("broken", "plugin.json", '{"name": "bro')
        cards = self.cards(gen_connectors.build_plugins, {"plugins": {"enabled": ["reader"]}})
        self.assertEqual(cards["reader"]["ds"], "Reads public posts.")
        self.assertEqual(cards["broken"]["ds"], "Custom plugin in plugins/.")

    def test_a_browser_of_ones_own_comes_before_the_cloud(self):
        """Hermes goes to browser.cdp_url first, whatever cloud is chosen."""
        cloud = {"engine": "auto", "cloud_provider": "browserbase"}
        cards = self.cards(gen_connectors.build_web, {"browser": {**cloud, "cdp_url": "http://127.0.0.1:9222"}})
        self.assertEqual((cards["Your own Chrome"]["status"], cards["Browserbase"]["status"]), ("on", "off"))
        self.assertNotIn("9222", str(cards), "an address is nobody's business on a page")
        self.assertEqual(self.cards(gen_connectors.build_web, {"browser": {**cloud, "cdp_url": ""}})["Browserbase"]["status"], "on")


class MemoryCalls(SetupCase):
    def test_the_tools_of_the_memory_plugin_are_calls_of_the_memory(self):
        self.tables()
        self.answer("openai-codex", "gpt-5.6-terra", 0.0, status="included")
        for name, times in (("memory", 3), ("fact_store", 5), ("fact_feedback", 2), ("web_search", 9)):
            self.tool(name, times)
        self.assertEqual(build.collect_kpis(self.cfg)["MEMCALLS"], 10)


class ScheduleInWords(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_lang, "en")
        i18n.set_lang("en")

    def said(self, expr: str) -> str:
        return gen_cron._sched_short({"kind": "cron", "expr": expr})

    def test_a_schedule_is_told_in_words(self):
        for expr, words in (("17 * * * *", "every hour at :17"), ("0 * * * *", "every hour at :00"),
                            ("55 3,9,15,21 * * *", "daily 03:55, 09:55, 15:55, 21:55"), ("0 9,18 * * 1-5", "weekdays 09:00, 18:00"),
                            ("0 22 * * 1,4", "Mon, Thu 22:00"), ("0 22 * * 0,7", "Sun 22:00"), ("0 9 * * 1-3,6", "Mon, Tue, Wed, Sat 09:00"), ("0 9 * * 6,0", "Sat, Sun 09:00"), ("30 8 * * *", "daily 08:30"),
                            ("0 9 1 * *", "day 1 09:00"), ("*/15 * * * *", "every 15 min"), ("5 */6 * * *", "every 6 h")):
            self.assertEqual(self.said(expr), words, expr)

    def test_a_restriction_is_never_lost(self):
        """Half a schedule in words is worse than the code: "every 15 min" for a job of the working hours."""
        for expr in ("*/15 9-18 * * *", "*/15 * * * 1-5", "17 * * * 1", "17 * 1 * *", "0 */6 * * 0", "nonsense"):
            self.assertEqual(self.said(expr), expr)

    def test_in_every_language(self):
        i18n.set_lang("ru")
        self.assertEqual((self.said("17 * * * *"), self.said("0 22 * * 1,4")), ("каждый час в :17", "пн, чт 22:00"))
        i18n.set_lang("zh")
        self.assertNotRegex(self.said("17 * * * *") + self.said("0 22 * * 1,4"), "[A-Za-z*]")


class ADateIsTheOwnersDate(SetupCase):
    """A server lives by UTC, its owner does not: seven hours east of it the page named yesterday until the morning.

    The two zones are 26 hours apart, so at any moment and on any machine one of them has another date than UTC and the machine."""

    def owners(self):
        for hours in (14, -12):
            self.use({"timezone": {"offset_hours": hours}})
            yield timezone(timedelta(hours=hours))

    def committed(self):
        """Signed, and the owner has git show signatures: what it says of them stands before the answer."""
        self.yaml('{"model": "x"}')        # JSON is YAML too, and not every Python has a library for the rest

        def git(*args, said=""):           # in bytes: Windows would end the lines its own way
            return subprocess.run(["git", "-C", str(self.home), *args], check=True, capture_output=True, input=said.encode()).stdout.decode().strip()
        git("init", "-q")
        git("add", "config.yaml")
        who = f"A <a@example.com> {int(self.now)} +0000"
        git("update-ref", "HEAD", git("hash-object", "-t", "commit", "-w", "--stdin", said=(
            f"tree {git('write-tree')}\nauthor {who}\ncommitter {who}\n"
            "gpgsig -----BEGIN PGP SIGNATURE-----\n \n aaaa\n -----END PGP SIGNATURE-----\n\nfirst\n")))
        git("config", "log.showSignature", "true")

    def test_the_snapshot_of_the_capability_map(self):
        host = {"dot": "", "gwt": "", "sync": "", "sha": "", "commit": ""}
        for zone in self.owners():
            self.assertIn(f"snapshot <b>{datetime.now(zone):%Y-%m-%d}</b>", gen_connectors.build_page(self.cfg, "en", host))

    def test_the_day_the_numbers_of_the_overview_are_kept_under(self):
        for zone in self.owners():
            kept = self.home / "cache" / "dashboard-history.csv"
            kept.unlink(missing_ok=True)
            history.update({"facts": 7})
            self.assertEqual([line.split(",")[0] for line in kept.read_text(encoding="utf-8").splitlines()[1:]], [f"{datetime.now(zone):%Y-%m-%d}"])

    def test_the_day_a_file_without_git_was_changed(self):
        rules = self.home / "SHIELD.md"
        rules.write_text("x", encoding="utf-8")
        os.utime(rules, (self.now, self.now))
        for zone in self.owners():
            self.assertEqual(gen_security.file_git_date("SHIELD.md"), f"{datetime.fromtimestamp(self.now, zone):%Y-%m-%d}")

    def test_the_time_of_a_commit(self):
        """git names it in the zone of who committed, or of the machine."""
        self.committed()
        for zone in self.owners():
            at = datetime.fromtimestamp(int(self.now), zone)
            self.assertEqual(gen_security.file_git_date("config.yaml"), f"{at:%Y-%m-%d}")
            with mock.patch.object(gen_config, "HOME", str(self.home)), mock.patch.object(gen_config, "TRUTH_REF", "HEAD"), \
                    mock.patch.object(gen_config, "read_yaml", json.loads):
                self.assertRegex(gen_config.load_truth()[1], rf"^[0-9a-f]{{4,}} · {at:%Y-%m-%d %H:%M}$")

    def test_the_config_tab_where_the_settings_name_the_zone_only(self):
        """A program of its own makes it and reads the settings anew; the offset the build finds for the name is not in them."""
        self.committed()
        (self.home / "hermes-agent" / "hermes_cli").mkdir(parents=True)
        (self.home / "hermes-agent" / "hermes_cli" / "config.py").write_text("DEFAULT_CONFIG = {'model': ''}\n", encoding="utf-8")
        (self.home / "hermes-agent" / "yaml.py").write_text("import json\nsafe_load = json.loads\n", encoding="utf-8")
        given = self.home / "dashboard.json"
        given.write_text('{"timezone": {"name": "Pacific/Kiritimati"}}', encoding="utf-8")
        env = {**os.environ, "HERMES_DASHBOARD_CONFIG": str(given), "HERMES_DASHBOARD_TRUTH_REF": "HEAD", "PYTHONIOENCODING": "utf-8"}
        made = subprocess.run([sys.executable, "-m", "hermes_dashboard.gen_config"], cwd=Path(__file__).resolve().parent.parent, env=env,
                              capture_output=True, encoding="utf-8")
        try:
            at = datetime.fromtimestamp(int(self.now), ZoneInfo("Pacific/Kiritimati"))
        except ZoneInfoNotFoundError:          # Windows without tzdata: the zone of the machine, and still not UTC
            at = datetime.fromtimestamp(int(self.now))
        self.assertRegex(made.stdout, rf"<b>HEAD</b> \([0-9a-f]{{4,}} · {at:%Y-%m-%d %H:%M}\)", made.stderr)


if __name__ == "__main__":
    unittest.main()
