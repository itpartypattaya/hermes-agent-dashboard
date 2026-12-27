"""«Tirith fail-open»: how often the scanner of commands failed and let one through, and whether there is a scanner at all.

Hermes had one inside up to 0.21.5. Since then it is a plugin; the lines are what the plugins write (WARNING, so each one goes
into agent.log and into errors.log).
"""
from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path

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
                     "tirith spawn failed: [Errno 2]", "tirith timed out after 5s"):
            self.log("errors.log", (HOUR, said))
            self.assertEqual(gen_security.tirith_failures_7d()[0], 1, said)

    def test_a_finding_and_a_blocked_command_are_the_scanner_at_work(self):
        self.plugin()
        self.log("errors.log", (HOUR, "our-tirith: finding mode=approve rules=pipe_to_shell severity=HIGH"), (HOUR, "tirith plugin: kind=block action=ask"))
        self.assertEqual(gen_security.tirith_failures_7d(), (0, None))

    def test_one_failure_in_two_files_is_one(self):
        self.plugin()
        records = [(5 * HOUR, "tirith: scan failed: a"), (4 * HOUR, "tirith: scan failed: a"), (3 * HOUR, "tirith: scan failed: a")]
        self.log("agent.log", *records)
        self.log("errors.log", *records)
        n, last = gen_security.tirith_failures_7d()
        self.assertEqual(n, 3)
        self.assertAlmostEqual(last, self.now - 3 * HOUR, delta=2)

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
        for make in (self.plugin, lambda: self.yaml("security:\n  tirith_enabled: true\n")):
            make()
            tile, attention = self.said()
            self.assertIn("0 · clean", tile)
            self.assertIn("Command scanner", attention)

    def test_and_one_that_has_failed_is_an_alarm(self):
        self.plugin()
        self.log("errors.log", (HOUR, "our-tirith: scan failed: plugin error OSError"))
        tile, attention = self.said()
        self.assertIn("1", tile)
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
