"""«Errors in the log»: which part of Hermes breaks and on how many days, without a word of what the log says.

The lines are what Hermes v1.1.1 writes (hermes_logging.py, _LOG_FORMAT), a new file after every two megabytes.
"""
from __future__ import annotations

import os
import re
import sys
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_channels import ChannelCase  # noqa: E402
from test_honest_numbers import DAY, HOUR, HomeCase, text  # noqa: E402

from hermes_dashboard import gen_log_errors, i18n  # noqa: E402

PRIVATE = "aunt-petunia at http://10.9.8.7:8443"


class LogCase(HomeCase):
    def line(self, ago: float, module: str, level="ERROR", said=PRIVATE, tag="") -> str:
        return datetime.fromtimestamp(self.now - ago).strftime("%Y-%m-%d %H:%M:%S") + f",123 {level}{tag} {module}: {said}\n"

    def log(self, *lines: str, name="errors.log"):
        (self.home / "logs").mkdir(exist_ok=True)
        (self.home / "logs" / name).write_bytes(b"".join(x if isinstance(x, bytes) else x.encode() for x in lines))

    def card(self) -> str:
        self.html = gen_log_errors.card(gen_log_errors.collect(self.now))
        return text(self.html)

    def counts(self) -> dict:
        return {gen_log_errors.label(r["part"]): (r["count"], r["days"]) for r in gen_log_errors.collect(self.now)["rows"]}


class WhatIsCounted(LogCase):
    def test_an_outburst_and_something_that_keeps_breaking_look_different(self):
        # noon, so that the hour of the outburst does not fall on two dates
        noon = (self.now - datetime.now().replace(hour=12, minute=0, second=0).timestamp()) % DAY
        self.log(*[self.line(13 * DAY, "x", "WARNING")], *[self.line(6 * DAY + noon - n, "telethon.network.mtprotosender") for n in range(56)],
                 *[self.line(d * DAY + noon, "cron.scheduler") for d in range(1, 8)])
        self.assertEqual(self.counts(), {"Telegram": (56, 1), "Cron": (7, 7)})
        said = self.card()
        self.assertIn("on 1 day", said)
        self.assertIn("on 7 days", said)

    def test_every_file_of_the_log_is_read(self):
        """The newest one alone began the day before yesterday, after a storm of warnings, and knew of two errors out of five."""
        self.log(self.line(40 * DAY, "gateway.run"), self.line(12 * DAY, "gateway.run"), name="errors.log.2")
        self.log(self.line(9 * DAY, "gateway.run"), self.line(5 * DAY, "gateway.run"), name="errors.log.1")
        self.log(self.line(2 * DAY, "gateway.run"), self.line(HOUR, "gateway.run"))
        self.assertEqual(self.counts(), {"Gateway": (5, 5)})
        self.assertIn("14 days", self.card())

    def test_an_error_every_day_is_fourteen_days_and_not_fifteen(self):
        self.log(self.line(30 * DAY, "x", "WARNING"), *[self.line(d * DAY, "gateway.run") for d in range(20, -1, -1)])
        self.assertEqual(self.counts(), {"Gateway": (14, 14)})
        self.assertEqual(self.card().count("on 14 days"), 1)

    def test_warnings_and_the_lines_of_a_traceback_are_no_errors(self):
        self.log(self.line(3 * HOUR, "telethon.client.updates", "WARNING"), self.line(2 * HOUR, "tools.vision_tools", tag=" [20261227_0301_ab12cd]"),
                 "Traceback (most recent call last):\n", '  File "/srv/petunia/x.py", line 3, in run\n', "ERROR gateway.run: said a program\n",
                 "ValueError: 2026-12-27\n", "  the child said: " + self.line(HOUR, "cron.scheduler"), self.line(HOUR, "agent.loop", "CRITICAL"))
        self.assertEqual(self.counts(), {"Tools": (1, 1), "Agent and models": (1, 1)})

    def test_a_clock_that_ran_ahead(self):
        self.log(self.line(3 * DAY, "x", "WARNING"), self.line(HOUR, "gateway.run"), self.line(-2 * DAY, "gateway.run"))
        self.assertEqual(self.counts(), {"Gateway": (1, 1)})

    def test_a_file_that_has_just_been_moved_on(self):
        """Hermes renames the files while the page is built: what is gone at its old name must not take the others along."""
        self.log(self.line(2 * HOUR, "x", "WARNING"), name="errors.log.1")
        self.log(self.line(HOUR, "gateway.run"))
        real = gen_log_errors.log_records

        def moved(path):
            if path.name == "errors.log.1":
                raise FileNotFoundError(path)
            return real(path)
        with mock.patch.object(gen_log_errors, "log_records", moved):
            self.assertEqual(self.counts(), {"Gateway": (1, 1)})

    def test_a_record_cut_in_the_middle_and_a_foreign_encoding(self):
        self.log(self.line(2 * HOUR, "cron.scheduler", said="caf\u00e9").encode("latin-1"), self.line(HOUR, "gateway.run")[:29])
        self.assertEqual(self.counts(), {"Cron": (1, 1)})

    def test_the_parts_are_named_for_people(self):
        for module, name in {"telegram.ext.Updater": "Telegram", "hermes_plugins.platforms__line.adapter": "LINE", "plugins.platforms.slack.adapter": "Slack", "utils.dates": "Other",
                             "tools.send_message_tool": "Tools", "speech.transcription.transcriber": "Tools", "agent.chat_completion_helpers": "Agent and models",
                             "gateway.run": "Gateway", "tui_gateway.ws": "App and commands", "hermes_plugins.holographic": "Plugins",
                             "hermes_plugins.platforms__petunia_chat": "Plugins", "petunia": "Other", "toolshed": "Other"}.items():
            self.assertEqual(gen_log_errors.label(gen_log_errors.part_of(module)), name, module)


class WhatThePageSays(LogCase):
    def test_nothing_of_the_text_and_no_name_from_outside(self):
        """A line inside a traceback can look like a record; what stands in the place of the module is then somebody's words."""
        self.log(self.line(HOUR, "gateway.run"), self.line(HOUR, "petunia@example.org"), self.line(HOUR, "hermes_plugins.petunia_diary"))
        self.card()
        for lang in ("en", "ru", "zh", "ar"):
            i18n.set_lang(lang)
            self.card()
            self.assertNotIn("petunia", self.html, lang)
            self.assertNotIn("10.9.8.7", self.html, lang)

    def test_a_young_log_says_since_when(self):
        self.log(self.line(3 * DAY, "x.y", "WARNING"), self.line(HOUR, "gateway.run"))
        said = self.card()
        self.assertIn("since " + datetime.fromtimestamp(self.now - 3 * DAY, gen_log_errors.tz()).strftime("%d.%m"), said)
        self.assertNotIn("14 days", said)
        # of the days before it nothing is known: a dot, not the thin line of a quiet day
        self.assertEqual(self.html.count('<i class="na">'), 14 - 4)

    def test_no_errors_and_no_log_are_two_answers(self):
        self.assertIn("missing or cannot be read", self.card())
        self.log("not a log of Hermes\n" * 5)
        self.assertIn("missing or cannot be read", self.card())
        self.log()
        self.assertIn("Hermes has written down no errors in this time.", self.card())
        self.log(self.line(20 * DAY, "gateway.run"), self.line(HOUR, "x", "WARNING"))
        self.assertIn("Hermes has written down no errors in this time.", self.card())

    @unittest.skipUnless(hasattr(time, "tzset"), "the zone of a process can only be changed on POSIX")
    def test_the_time_is_shown_in_the_zone_of_the_owner(self):
        """The log is in the time of the machine; on most servers that is UTC, and the owner lives elsewhere."""
        self.use({**self.conf, "timezone": {"offset_hours": 7}})
        before = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "UTC"
            time.tzset()
            self.now = datetime(2026, 12, 27, 23, 0).timestamp()
            self.log("2026-12-27 21:30:00,001 ERROR gateway.run: x\n")
            self.assertIn("28.12 04:30", self.card())
        finally:
            os.environ.pop("TZ") if before is None else os.environ.update(TZ=before)
            time.tzset()


class OnThePage(ChannelCase, LogCase):
    def test_the_card_stands_on_the_cost_tab_and_raises_no_alarm(self):
        self.log(*[self.line(d * DAY, "gateway.run") for d in range(10)])
        _tile, html = self.page()
        self.assertRegex(html.split('id="v-cost"', 1)[1], r'id="logerrors"')
        self.assertNotIn("log", self.attention(html))

    def test_a_log_that_cannot_be_read_takes_nothing_along(self):
        (self.home / "logs" / "errors.log").mkdir(parents=True)
        _tile, html = self.page()
        self.assertIn("missing or cannot be read", text(re.search(r'id="logerrors".*?</div></div>', html, re.S).group(0)))
        self.assertIn('id="v-cron"', html)


if __name__ == "__main__":
    unittest.main()
