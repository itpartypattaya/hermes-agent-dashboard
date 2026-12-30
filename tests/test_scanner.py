"""«Tirith fail-open»: how often the scanner of commands failed and let one through, and whether there is a scanner at all.

Hermes had one inside up to 0.21.5. Since then it is a plugin; the lines are what the plugins write (WARNING, so each one goes
into agent.log and into errors.log).
"""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_channels import ChannelCase  # noqa: E402
from test_honest_numbers import DAY, HOUR, text  # noqa: E402

from hermes_dashboard import gen_security  # noqa: E402


class ScannerCase(ChannelCase):
    def setUp(self):
        super().setUp()
        for log in (self.home / "logs").glob("*.log*"):
            log.unlink()
        self.yaml("model:\n  provider: x\n")

    def yaml(self, said: str):
        (self.home / "config.yaml").write_text(said, encoding="utf-8")

    def plugin(self, name="our-tirith", on=True):
        folder = self.home / "plugins" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "plugin.yaml").write_text(f"name: {name}\nversion: 1.0.0\ndescription: d\n", encoding="utf-8")
        self.yaml(f"plugins:\n  {'enabled' if on else 'disabled'}:\n    - {name}\n")

    def log(self, name: str, *records: tuple):
        (self.home / "logs").mkdir(exist_ok=True)
        (self.home / "logs" / name).write_text("".join(
            datetime.fromtimestamp(self.now - ago).strftime("%Y-%m-%d %H:%M:%S") + f",{ms:03} WARNING hermes_plugins.tirith: {said}\n"
            for ms, (ago, said) in enumerate(records)), encoding="utf-8")


class WhatIsAFailure(ScannerCase):
    def test_the_words_of_the_plugins_and_of_the_old_core(self):
        self.plugin()
        for said in ("our-tirith: scan failed: timeout after 5s", "tirith plugin: a command ran without a tirith check because fail_closed is off (not found)",
                     "tirith spawn failed: [Errno 2]", "tirith timed out after 5s", "tirith returned unexpected exit code 9"):
            self.log("errors.log", (HOUR, said))
            self.assertEqual(gen_security.tirith_failures_7d()[0], 1, said)

    def test_a_finding_and_a_blocked_command_are_the_scanner_at_work(self):
        self.plugin()
        self.log("errors.log", (HOUR, "our-tirith: finding mode=approve rules=pipe_to_shell severity=HIGH"), (HOUR, "tirith plugin: kind=block action=ask"))
        self.assertEqual(gen_security.tirith_failures_7d(), (0, None))

    def test_a_command_that_looks_for_the_words_is_not_a_failure(self):
        """The agent greps its own log; Hermes writes the command down as information, and that is not in errors.log."""
        self.plugin()
        self.log("agent.log", (HOUR, "terminal: grep 'tirith: scan failed' logs/errors.log"))
        self.log("errors.log", (HOUR, "something else"))
        self.assertEqual(gen_security.tirith_failures_7d(), (0, None))

    def test_one_failure_in_two_files_is_one(self):
        self.use({**self.conf, "security": {"log_files": ["logs/agent.log", "logs/errors.log"]}})
        self.plugin()
        records = [(5 * HOUR, "tirith: scan failed: a"), (4 * HOUR, "tirith: scan failed: a"), (3 * HOUR, "tirith: scan failed: a")]
        self.log("agent.log", *records)
        self.log("errors.log", *records)
        n, last = gen_security.tirith_failures_7d()
        self.assertEqual(n, 3)
        self.assertAlmostEqual(last, self.now - 3 * HOUR, delta=2)

    def test_every_failure_of_one_log_counts(self):
        """A scanner of the owner's own may write no date, and a command that is tried again fails in the same words. Each time a
        command went through unchecked; only the copy of it in the second file is not one more."""
        self.use({**self.conf, "security": {"tirith_regex": "engine failed", "log_files": ["logs/agent.log", "logs/errors.log"]}})
        (self.home / "logs").mkdir(exist_ok=True)
        dated = datetime.fromtimestamp(self.now - HOUR).strftime("%Y-%m-%d %H:%M:%S") + ",120 WARNING guard: two commands\n"
        for said, times in (("engine failed\n" * 3, 3), (dated + "  engine failed\n" * 2, 2)):
            (self.home / "logs" / "agent.log").write_text("started\n" + said, encoding="utf-8")
            (self.home / "logs" / "errors.log").unlink(missing_ok=True)
            self.assertEqual(gen_security.tirith_failures_7d()[0], times, "in one file")
            (self.home / "logs" / "errors.log").write_text(said, encoding="utf-8")
            self.assertEqual(gen_security.tirith_failures_7d()[0], times, "the same ones in two files")

    def test_the_oldest_file_belongs_to_the_week_too(self):
        """A storm of warnings of something else moves the failures of the day before yesterday there."""
        self.plugin()
        self.log("errors.log.2", (2 * DAY, "tirith: scan failed: a"), (9 * DAY, "tirith: scan failed: b"))
        self.log("errors.log", (HOUR, "something else"))
        self.assertEqual(gen_security.tirith_failures_7d()[0], 1)


class WhetherThereIsAScanner(ScannerCase):
    def said(self) -> tuple[str, str]:
        """(the tile or "", the block "Needs attention") of a real build."""
        _tile, html = self.page()
        return (text(html.split("Tirith fail-open", 1)[1].split("</div></div>", 1)[0]) if "Tirith fail-open" in html else ""), self.attention(html)

    def test_no_scanner_is_not_a_clean_one(self):
        self.log("errors.log", (HOUR, "something else"))
        for make in (lambda: None, lambda: self.plugin(on=False), lambda: self.plugin("holographic")):
            make()
            tile, attention = self.said()
            self.assertEqual(tile, "")
            self.assertNotIn("scanner", attention.lower())

    def test_a_scanner_that_works_is(self):
        self.log("errors.log", (HOUR, "something else"))
        for make in (self.plugin, lambda: self.yaml("security:\n  tirith_enabled: true\n"), lambda: self.yaml("security:\n  tirith_enabled: Yes\n"), self.by_its_folder):
            make()
            tile, attention = self.said()
            self.assertIn("0 · clean", tile)
            self.assertIn("Command scanner", attention)

    def test_a_python_without_a_yaml_library_knows_it_too(self):
        """As on the servers of the tests, and at an owner whose system python builds the page."""
        with mock.patch.object(gen_security.gen_connectors, "load_yaml_config", return_value=None):
            for on in (True, False):
                self.plugin(on=on)
                self.use(self.conf)
                self.assertEqual(gen_security.scanner_configured(), on)
            self.yaml("plugins:\n  enabled: [our-tirith, other]\n  disabled: [our-tirith]\n")
            self.use(self.conf)
            self.assertFalse(gen_security.scanner_configured(), "the list of the disabled is stronger")

    def test_the_settings_of_other_plugins_do_not_answer_for_it(self):
        """Under `plugins:` stand the settings of every plugin, in whatever order the file was written."""
        self.plugin()
        entries = "  entries:\n    voice:\n      enabled: true\n      disabled:\n        - our-tirith\n"
        for lists, on in (("  enabled:\n    - our-tirith\n", True), ("  enabled:\n  - our-tirith\n", True), ("  disabled: [our-tirith]\n  enabled: []\n", False)):
            for said in (entries + lists, lists + entries):
                self.yaml("\ufeffplugins:\n" + said + "model:\n  provider: x\n")
                self.use(self.conf)
                self.assertEqual(gen_security.scanner_configured(), on, said)

    def test_a_setting_carried_over_from_an_old_hermes_is_no_scanner(self):
        self.yaml("_config_version: 61\nsecurity:\n  tirith_enabled: true\n")
        self.log("errors.log", (HOUR, "something else"))
        self.assertEqual(self.said()[0], "")
        self.assertNotIn("Tirith", self.page()[1].split('id="security"', 1)[-1][:3000])

    def test_a_plugin_in_a_folder_of_plugins(self):
        folder = self.home / "plugins" / "security" / "guard"
        folder.mkdir(parents=True)
        (folder / "plugin.yaml").write_text("name: tirith-guard\nversion: 1.0.0\ndescription: d\n", encoding="utf-8")
        self.yaml("plugins:\n  enabled:\n    - security/guard\n")
        self.assertTrue(gen_security.scanner_configured())

    def by_its_folder(self):
        self.plugin("command-scanner")
        (self.home / "plugins" / "command-scanner").rename(self.home / "plugins" / "tirith")

    def test_settings_copied_from_the_old_example_are_not_a_scanner(self):
        """Up to v0.20.0 the example had the words and the logs of that time. Whoever began with it has them, and has chosen nothing."""
        self.use({**self.conf, "security": json.loads(json.dumps(gen_security.FORMER))})
        self.log("errors.log.2", (HOUR, "tirith plugin: a command ran without a tirith check because fail_closed is off (spawn)"))
        self.assertEqual(self.said()[0], "")
        self.plugin()
        self.assertEqual(gen_security.tirith_failures_7d()[0], 1, "with a scanner the words and the logs of today are used")
        example = json.loads((ROOT / "dashboard.example.json").read_text(encoding="utf-8"))["security"]
        self.assertFalse({"tirith_regex", "log_files"} & set(example), "a copy of a default does not follow it")

    def test_and_one_that_has_failed_is_an_alarm(self):
        self.plugin()
        self.log("errors.log", (HOUR, "our-tirith: scan failed: plugin error OSError"))
        tile, attention = self.said()
        self.assertRegex(tile, r"7d 1 engine failed open")
        self.assertIn("The command scanner failed : commands ran unchecked", attention)

    def test_a_scanner_of_another_make(self):
        """Whoever has given its words in dashboard.json has one."""
        self.use({**self.conf, "security": {"tirith_regex": "engine failed"}})
        self.log("errors.log", (HOUR, "engine failed"))
        self.assertEqual(gen_security.tirith_failures_7d()[0], 1)
        self.use({**self.conf, "security": {"tirith_regex": ""}})
        self.assertIsNone(gen_security.tirith_failures_7d())


if __name__ == "__main__":
    unittest.main()
