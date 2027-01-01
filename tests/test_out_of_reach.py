"""What cannot be read does not look as if there were nothing: no empty page in the place of a good one, no history begun anew, no zero.

A slip in a path gave a page full of dashes and the exit code 0. The cases with users of their own are in test_unroot.py.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import hermes_words  # noqa: F401 — switches the real `hermes` of this machine off
import scratch
from hermes_dashboard import build, common, config, gen_speech, gen_usage, history, settings
from test_other_setups import SetupCase, text


def closed(*names):
    """Files that are there and that the system does not open, on Windows and for root as well."""
    real = Path.open

    def opened(self, *args, **kw):
        if self.name in names:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *args, **kw)
    return mock.patch.object(Path, "open", opened)


class ASlipInAPath(SetupCase):
    def setUp(self):
        super().setUp()
        self.tables()
        self.answer("openai-codex", "gpt-5.6-terra")
        self.outside = scratch.folder("hd-outside-")
        self.pages = self.outside / "pages"
        self.settings = self.outside / "dashboard.json"
        self.settings.write_text(json.dumps({"paths": {"out_dir": str(self.pages)}, "i18n": {"default": "en", "languages": ["en"]}}), encoding="utf-8")
        os.environ.pop("HERMES_DASHBOARD_CONFIG", None)

    def built(self, *args):
        with contextlib.redirect_stderr(io.StringIO()):
            return build.main(list(args))

    def refused(self, *args) -> str:
        with self.assertRaises(SystemExit) as end:
            self.built(*args)
        self.assertNotIn(end.exception.code, (0, None))
        return str(end.exception)

    def test_a_folder_of_hermes_that_is_not_there(self):
        """cron of root does not know HERMES_HOME and looks into /root/.hermes."""
        self.assertEqual(self.built("--config", str(self.settings)), 0)
        good = (self.pages / "index.html").read_bytes()
        self.assertIn(b"gpt-5.6-terra", good)
        wrong = self.outside / "hermse"
        with mock.patch.dict(os.environ, {"HERMES_HOME": str(wrong)}):
            self.assertIn(str(wrong), self.refused("--config", str(self.settings)))
        self.assertEqual((self.pages / "index.html").read_bytes(), good)
        self.assertFalse(wrong.exists())
        (wrong / "cache").mkdir(parents=True)           # what earlier versions have left there
        with mock.patch.dict(os.environ, {"HERMES_HOME": str(wrong)}):
            self.assertIn(str(wrong), self.refused("--config", str(self.settings)))
        self.assertEqual((self.pages / "index.html").read_bytes(), good)

    def test_a_settings_file_that_is_not_there(self):
        """The one in the home of Hermes is another one, with other pages."""
        (self.home / "dashboard").mkdir()
        (self.home / "dashboard" / "dashboard.json").write_text(json.dumps({"paths": {"out_dir": str(self.outside / "others")}}), encoding="utf-8")
        wrong = str(self.outside / "dashbord.json")
        self.assertIn(wrong, self.refused("--config", wrong))
        with mock.patch.dict(os.environ, {"HERMES_DASHBOARD_CONFIG": wrong}):
            self.assertIn(wrong, self.refused())
        self.assertFalse((self.outside / "others").exists())

    def test_a_new_hermes_gets_its_pages(self):
        """Its folder is still empty, and nothing good is there to be lost."""
        fresh = self.outside / "fresh"
        fresh.mkdir()
        with mock.patch.dict(os.environ, {"HERMES_HOME": str(fresh)}):
            self.assertEqual(self.built("--config", str(self.settings)), 0)
            (fresh / "config.yaml").write_text("model:\n  default: gpt-5.6-terra\n", encoding="utf-8")
            self.assertEqual(self.built("--config", str(self.settings)), 0)
        self.assertIn(b"gpt-5.6-terra", (self.pages / "index.html").read_bytes())

    def test_the_settings_page_starts_before_there_is_a_file(self):
        """The first save makes the file, at the place that was named; until then the page can build with what is known."""
        new = self.outside / "new" / "dashboard.json"
        with mock.patch.object(settings, "ThreadingHTTPServer"), contextlib.redirect_stderr(io.StringIO()):
            settings.main(["--config", str(new), "--port", "0"])
        state = settings.Handler.state
        commands = []

        def ran(cmd, **_kw):
            commands.append(cmd)
            return mock.Mock(returncode=0, stdout="", stderr="")

        def rebuilt():
            state.rebuild()
            end = time.time() + 10
            while state.build_running and time.time() < end:
                time.sleep(0.01)
            return commands[-1]
        with mock.patch.object(settings.subprocess, "run", ran):
            self.assertNotIn("--config", rebuilt())
            self.assertIsNone(state.save_config_raw('{"agent": {"name": "New"}}'))
            self.assertEqual(json.loads(new.read_text(encoding="utf-8")), {"agent": {"name": "New"}})
            self.assertEqual(rebuilt()[-2:], ["--config", str(new)])

    def test_the_first_save_during_a_build_is_in_the_next_one(self):
        new = self.outside / "new" / "dashboard.json"
        with contextlib.redirect_stderr(io.StringIO()):
            state = settings.State(config.load_config(str(new), may_be_new=True))
        commands = []

        def ran(cmd, **_kw):
            commands.append(list(cmd))
            if len(commands) == 1:              # the owner saves and asks for a build while this one is at work
                self.assertIsNone(state.save_config_raw('{"agent": {"name": "New"}}'))
                state.rebuild()
            return mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(settings.subprocess, "run", ran):
            state.rebuild()
            end = time.time() + 10
            while (state.build_running or len(commands) < 2) and time.time() < end:
                time.sleep(0.01)
        self.assertNotIn("--config", commands[0])
        self.assertEqual(commands[1][-2:], ["--config", str(new)])

    def test_settings_in_the_usual_place_that_cannot_be_read(self):
        """Not named, but there: the defaults would lead to other pages."""
        (self.home / "dashboard").mkdir()
        usual = self.home / "dashboard" / "dashboard.json"
        usual.write_text("{}", encoding="utf-8")
        real = os.stat

        def stat(path, *args, **kw):
            if str(path) == str(usual):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, *args, **kw)
        with mock.patch.object(config.os, "stat", stat), mock.patch.object(Path, "read_text", side_effect=PermissionError(13, "Permission denied")):
            self.assertIn(str(usual), self.refused("--out", str(self.pages)))

    def test_without_a_name_the_settings_are_optional(self):
        self.assertEqual(self.built("--out", str(self.pages), "--lang", "en"), 0)
        self.assertTrue((self.pages / "index.html").is_file())


class AFileThatCannotBeRead(SetupCase):
    def test_the_history_of_the_overview_is_left_as_it_is(self):
        path = self.home / "cache" / "dashboard-history.csv"
        days = [(common.today() - timedelta(days=n)).isoformat() for n in range(30, 0, -1)]
        kept = "date,facts,input7d,fallback7,sess7\n" + "".join(f"{d},5,10,0,3\n" for d in days)
        path.write_text(kept, encoding="utf-8")
        said = io.StringIO()
        with closed(path.name), contextlib.redirect_stderr(said):
            change = history.update({"facts": 7})
        self.assertEqual(path.read_text(encoding="utf-8"), kept)
        self.assertIn(path.name, said.getvalue())
        self.assertEqual(change["facts"], (7.0, None))
        self.assertEqual(history.update({"facts": 7})["facts"], (7.0, 5.0))
        self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 32)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes here")
    def test_a_pipe_in_the_place_of_a_file_does_not_hold_the_build(self):
        """It is opened until somebody writes into it, and nobody does."""
        (self.home / "logs").mkdir()
        for name in ("cache/dashboard-history.csv", "logs/agent.log"):
            os.mkfifo(self.home / name)
        code = ("import sys\nfrom hermes_dashboard import config, gen_usage, history\nconfig.set_current(config.Config({}))\n"
                "history.update({'facts': 7})\ngen_usage.log_count('x')\n")
        subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=dict(os.environ, HERMES_HOME=str(self.home)), check=True, timeout=15)

    def test_half_of_the_log_is_not_shown_as_all_of_it(self):
        (self.home / "logs").mkdir()
        line = "2026-12-31 10:00:00,000 INFO tools.transcription_tools: Transcribed 3 s\n"
        for name in ("agent.log.1", "agent.log"):
            (self.home / "logs" / name).write_text(line, encoding="utf-8")

        def read(_said):
            return "x", {}
        self.assertEqual(gen_speech._read_log(read, None)["count"], {"x": 2})
        with closed("agent.log"):
            self.assertIsNone(gen_speech._read_log(read, None))

    def test_a_closed_log_is_a_dash_and_the_money_stays(self):
        self.tables()
        self.answer("anthropic", "claude-sonnet-5", cost=1.0)
        (self.home / "logs").mkdir()
        (self.home / "logs" / "agent.log").write_text("2026-12-31 10:00:00,000 INFO stt: Transcribed 3 s\n", encoding="utf-8")
        self.assertRegex(text("".join(gen_usage.build())), r"STT · speech · log since 31\.12\.?\d*\s+1\b")
        self.cfg.memo = {}
        with closed("agent.log"):
            page = text("".join(gen_usage.build()))
        self.assertRegex(page, r"STT · speech · log\s+—")
        self.assertIn("claude-sonnet-5", page)


if __name__ == "__main__":
    unittest.main()
