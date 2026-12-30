"""Can the agent be written to: the channels in the tile of the gateway and in "Needs attention".

The files are what Hermes v1.1.1 writes into gateway_state.json (gateway/status.py), with the reasons it puts there.
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_honest_numbers import DAY, HOUR, HomeCase, text  # noqa: E402

from hermes_dashboard import build, gen_channels, i18n, settings, sysinfo  # noqa: E402

PRIVATE = "cannot reach http://10.9.8.7:8443 as aunt-petunia"
PID, STARTED = 4242, 1000


class ChannelCase(HomeCase):
    def channel(self, state="connected", **kw) -> dict:
        return {"state": state, "error_code": None, "error_message": None, "updated_at": self.iso(5 * HOUR), "writer_pid": PID,
                "writer_start_time": STARTED, "needs_attention": False, "retrying_since": None, "listener_base": None, **kw}

    def state(self, channels, ago=20, **kw):
        self.write(json.dumps({"pid": PID, "kind": "hermes-gateway", "start_time": STARTED, "gateway_state": "running", "exit_reason": None,
                               "updated_at": self.iso(ago), "platforms": channels, **kw}))

    def write(self, said: str):
        (self.home / "gateway_state.json").write_text(said, encoding="utf-8")

    def page(self, gateway="active", lang="en") -> tuple[str, str]:
        """(the tile of the gateway, the whole page) of a real build."""
        out, log = self.home / "out", io.StringIO()
        with mock.patch.object(build, "run_collectors"), mock.patch.object(sysinfo, "gateway_state", return_value=gateway), \
                contextlib.redirect_stderr(log), contextlib.redirect_stdout(log):
            build.build_all(self.cfg, only_lang=lang, out_dir=out)
        i18n.set_lang("en")
        self.log = log.getvalue()
        html = next(p for p in out.glob("index*.html")).read_text(encoding="utf-8")
        return re.search(r'<div class="kpi [^"]*"><div class="l"><span class="pip.*?</div></div>', html, re.S).group(0), html

    def in_order(self, html: str) -> str:
        """The names under "Needs attention" that were checked and are fine."""
        return text(html.split('class="att-ok"', 1)[1].split("</div>", 1)[0]).lower()

    def attention(self, html: str) -> str:
        return text(html.split('id="attention"', 1)[1].split('id="tiles"', 1)[0])


class TheTile(ChannelCase):
    def test_all_is_well(self):
        self.state({"telegram": self.channel(), "line": self.channel(), "api_server": self.channel(updated_at=self.iso(1), metrics={"n": 1})})
        tile, html = self.page()
        self.assertIn("3 channels connected", text(tile))
        self.assertIn('class="kpi ok"', tile)
        self.assertNotIn("not connected", self.attention(html))
        self.assertIn("channels", self.in_order(html))

    def test_in_order_is_only_what_is(self):
        """The tile and the list of what was checked and is fine must not say two things."""
        for channel in (self.channel("retrying"), self.channel("fatal"), self.channel("paused")):
            self.state({"telegram": channel})
            self.assertNotIn("channels", self.in_order(self.page()[1]), channel["state"])

    def test_a_channel_that_is_looking_for_its_connection_is_named_and_raises_no_alarm(self):
        """Hermes tries again by itself; a page built in the middle of a short break must not cry."""
        for state in ("retrying", "connecting", "disconnected", "a_word_of_a_later_hermes", ["connected"]):
            self.state({"telegram": self.channel(state, error_message=PRIVATE), "line": self.channel()})
            tile, html = self.page()
            self.assertIn("1 channel connected · connection not confirmed: Telegram", text(tile), state)
            self.assertIn('class="kpi warn"', tile, state)
            self.assertNotIn("Telegram is not connected", self.attention(html), state)
            self.assertIn("connection not confirmed: Telegram", self.attention(html), "it is named among what could not be checked")
            self.assertNotIn("Nothing needs", self.attention(html), state)

    def test_what_the_owner_has_stopped_is_no_trouble(self):
        """The flag of an outage stays in the file when the channel is switched off afterwards."""
        self.state({"telegram": self.channel(), "line": self.channel("paused", error_message="on my way", needs_attention=True),
                    "slack": self.channel("disabled", needs_attention=True, retrying_since=self.iso(9 * HOUR))})
        tile, html = self.page()
        self.assertIn("1 channel connected · paused: LINE", text(tile))
        self.assertIn('class="kpi ok"', tile)
        self.assertNotIn("Slack", tile + self.attention(html))
        self.assertNotIn("not connected", self.attention(html))

    def test_the_channels_of_another_profile_are_not_shown_as_ours(self):
        self.state({"telegram": self.channel(), "work:slack": self.channel("fatal")})
        tile, html = self.page()
        self.assertIn("1 channel connected", text(tile))
        self.assertNotIn("slack", (tile + self.attention(html)).lower())


class TheAlarm(ChannelCase):
    def test_an_outage_hermes_itself_calls_long(self):
        self.state({"telegram": self.channel("retrying", needs_attention=True, retrying_since=self.iso(3 * HOUR), error_message=PRIVATE), "line": self.channel()})
        tile, html = self.page()
        self.assertIn("not connected: Telegram", text(tile))
        self.assertIn('class="kpi no"', tile)
        said = self.attention(html)
        self.assertIn("Telegram is not connected: the agent gets no messages from there", said)
        self.assertIn("3 h ago", said)

    def test_a_channel_that_never_started_has_no_time(self):
        for channel in (self.channel("retrying", needs_attention=True, error_code="adapter_unavailable"), self.channel("fatal", error_code="token_in_use_elsewhere")):
            self.state({"telegram": channel})
            said = self.attention(self.page()[1]).split("Telegram is not connected", 1)
            self.assertEqual(len(said), 2, channel["state"])
            self.assertNotIn("ago", said[1].split("→", 1)[0])

    def test_no_channel_has_come_up(self):
        """Then Hermes calls the gateway itself degraded, and that is when the owner needs the line most."""
        self.state({"telegram": self.channel("fatal"), "line": self.channel("fatal")}, gateway_state="degraded")
        self.assertIn("2 channels are not connected: LINE, Telegram", self.attention(self.page()[1]))

    def test_many_at_once(self):
        """Three names and the time of the longest outage."""
        self.state({n: self.channel("retrying", needs_attention=True, retrying_since=self.iso(h * HOUR)) for h, n in enumerate(("discord", "line", "slack", "telegram"), 3)})
        said = self.attention(self.page()[1])
        self.assertIn("4 channels are not connected: Discord, LINE, Slack…", said)
        self.assertIn("6 h ago", said)

    def test_in_a_mirrored_language(self):
        self.use({**self.conf, "i18n": {"languages": ["ar"], "default": "ar"}})
        self.state({"telegram": self.channel("fatal"), "line": self.channel()})
        tile, html = self.page(lang="ar")
        self.assertIn('dir="rtl"', html)
        for part in (tile, html.split('id="attention"', 1)[1].split('id="tiles"', 1)[0]):
            self.assertIn("Telegram", part)
            self.assertNotIn("connected", part)

    def test_no_reason_gets_onto_the_page_or_into_the_log(self):
        self.state({"telegram": self.channel("fatal", error_code="aunt-petunia", error_message=PRIVATE, listener_base="http://10.9.8.7")}, exit_reason=None)
        _tile, html = self.page()
        for part in ("petunia", "10.9.8.7"):
            self.assertNotIn(part, html + self.log)


class WhatCannotBeTrusted(ChannelCase):
    def test_a_file_that_says_nothing_sure(self):
        good = {"telegram": self.channel()}
        cases = {"stale": lambda: self.state(good, ago=600), "cut": lambda: self.write('{"pid": 42, "platf'), "empty": lambda: self.write(""),
                 "a list": lambda: self.write("[]"), "odd channels": lambda: self.state(["telegram"]), "an odd channel": lambda: self.state({"telegram": "connected"}),
                 "no time": lambda: self.state(good, updated_at=None),
                 "the watchdog has ended it": lambda: self.state(good, gateway_state="degraded", exit_reason="loop_liveness_watchdog"),
                 "killed from outside": lambda: self.state(good, exit_reason="unexpected_signal")}
        for name, make in cases.items():
            make()
            tile, html = self.page()
            self.assertNotIn("connected", text(tile), name)
            self.assertIn("channels (gateway_state.json)", self.attention(html), name)
            self.assertIn('id="v-cost"', html, name)

    def test_a_channel_an_earlier_run_has_left_behind(self):
        self.state({"telegram": self.channel(), "line": self.channel(writer_pid=17), "slack": self.channel(writer_start_time=5)})
        self.assertIn("1 channel connected", text(self.page()[0]))

    def test_the_start_of_one_process_told_a_second_apart(self):
        """macOS moves the time of its boot a little. Hermes stamps the head of the file every minute and a channel only when it changes."""
        for drift, there in ((150, True), (-150, True), (100_000, False)):
            self.state({"telegram": self.channel("fatal", writer_start_time=STARTED + drift)})
            self.assertEqual("not connected: Telegram" in text(self.page()[0]), there, drift)

    def test_a_system_that_does_not_say_when_a_process_began(self):
        """Then Hermes writes null at one place or at both. A channel that is down must not vanish over it."""
        for ours, its in ((None, STARTED), (STARTED, None), (None, None)):
            self.state({"telegram": self.channel("fatal", writer_start_time=its)}, start_time=ours)
            self.assertIn("not connected: Telegram", text(self.page()[0]), (ours, its))

    def test_a_gateway_that_is_down_has_no_connected_channels(self):
        """Its file is still fresh for two minutes. That it is down is one line, not two."""
        self.state({"telegram": self.channel()})
        tile, html = self.page(gateway="failed")
        self.assertNotIn("connected", text(tile))
        self.assertIn("Gateway is not running", self.attention(html))
        self.assertNotIn("gateway_state.json", self.attention(html))

    def test_a_hermes_without_the_file_and_a_gateway_without_channels(self):
        """Neither can ever be checked, and a line that never goes away is no line. Nor does the file a profile keeps from the time
        before another gateway began to serve it."""
        for make in (lambda: None, lambda: self.state({}), lambda: self.state({"telegram": self.channel()}, ago=9 * DAY, gateway_state="stopped")):
            make()
            tile, html = self.page()
            self.assertNotIn("connected", text(tile))
            self.assertNotIn("channels", self.attention(html))


class WhereNobodyCanAskSystemd(ChannelCase):
    """Windows, macOS, and the page inside Hermes when not the gateway itself has asked for it."""

    def test_the_file_knows_that_the_gateway_runs(self):
        self.state({"telegram": self.channel()})
        tile, _html = self.page(gateway="unknown")
        self.assertIn("running", text(tile))
        self.assertIn("1 channel connected", text(tile))

    def test_and_an_old_file_does_not(self):
        self.state({"telegram": self.channel()}, ago=600)
        tile, _html = self.page(gateway="unknown")
        self.assertIn("unknown", text(tile))


class SystemdThatKnowsNoSuchUnit(ChannelCase):
    """A gateway in Docker, under a user manager or in a terminal. `systemctl is-active` says "inactive" of a unit that is not there."""

    def test_the_gateway_is_running(self):
        self.state({"telegram": self.channel(), "line": self.channel("fatal")})
        tile, html = self.page(gateway="inactive")
        self.assertIn("running", text(tile))
        self.assertIn("not connected: LINE", text(tile))
        self.assertNotIn("Gateway is not running", self.attention(html))

    def test_without_a_fresh_word_of_its_own_it_is_stopped(self):
        good = {"telegram": self.channel()}
        for name, make in {"old": lambda: self.state(good, ago=600), "stopped": lambda: self.state(good, gateway_state="stopped"),
                           "ended": lambda: self.state(good, exit_reason="loop_liveness_watchdog"),
                           "no file": lambda: (self.home / "gateway_state.json").unlink()}.items():
            make()
            tile, html = self.page(gateway="inactive")
            self.assertIn("stopped", text(tile), name)
            self.assertIn("Gateway is not running", self.attention(html), name)

    def test_a_service_stopped_a_moment_ago(self):
        """Hermes leaves "running" in its file when a signal ends it, `systemctl stop` too (gateway/run_shutdown.py)."""
        self.state({"telegram": self.channel()}, ago=5)

        def systemd(since, now=90_000.0):
            def run(cmd, timeout=10):
                return {("systemctl", "is-active", "--", "hermes-gateway"): "inactive\n",
                        ("systemctl", "show", "--property=InactiveEnterTimestampMonotonic", "--", "hermes-gateway"):
                            since if isinstance(since, str) else f"InactiveEnterTimestampMonotonic={int(since * 1e6)}\n"}[tuple(cmd)]
            with mock.patch.object(sysinfo, "_run", run), mock.patch.object(sysinfo, "time", SimpleNamespace(monotonic=lambda: now)):
                return gen_channels.gateway(sysinfo.gateway_state(), gen_channels.collect())
        self.assertEqual([systemd(90_000 - ago) for ago in (5, 179, 180, 40_000)], ["inactive", "inactive", "active", "active"])
        self.assertEqual(systemd(0), "active", "a unit nobody knows")
        self.assertEqual(systemd(0, now=60.0), "active", "and that on a machine that has just started")
        self.assertEqual(systemd(""), "active", "an old systemd")

    def test_the_page_of_a_service_stopped_a_moment_ago(self):
        self.state({"telegram": self.channel()}, ago=5)
        with mock.patch.object(sysinfo, "gateway_just_stopped", return_value=True):
            tile, html = self.page(gateway="inactive")
        self.assertIn("stopped", text(tile))
        self.assertNotIn("connected", text(tile))
        self.assertIn("Gateway is not running", self.attention(html))

    def test_the_settings_page_says_the_same(self):
        self.state({"telegram": self.channel()})
        for said, shown in (("inactive", "running"), ("failed", "crashed")):
            with mock.patch.object(sysinfo, "gateway_state", return_value=said):
                self.assertEqual(settings.Handler._host_info(None)["gwt"], shown)



if __name__ == "__main__":
    unittest.main()
