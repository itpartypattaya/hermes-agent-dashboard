"""Root builds the pages of an agent that runs as another user, and nothing the agent puts in the way gives it anything of root.

In v0.21.2 root started nothing of the agent any more, but still read and wrote in its home, where a file can be a link to
anywhere. The tests that need root start the command itself, as cron does, over a home with traps:
`sudo python3 -m unittest tests.test_unroot`. The others play the child that asks for more than it may.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shlex
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import scratch
from hermes_dashboard import build, common, config, provider_status, settings, unroot, whose
from test_whose import AGENT, AnotherUserCase, script

SECRET = "only-root-may-read-this"
AS_ROOT = os.name == "posix" and os.geteuid() == 0


@unittest.skipUnless(AS_ROOT, "needs root")
class RootCase(AnotherUserCase):
    def setUp(self):
        super().setUp()
        self.home.chmod(0o755)
        self.outside.chmod(0o755)
        self.notes.chmod(0o666)
        self.engine = Path("/opt") / self.outside.name          # as the README says; the checkout may lie in a folder nobody else can enter
        shutil.copytree(ROOT, self.engine, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests", ".claude"))
        self.addCleanup(shutil.rmtree, self.engine)
        for top, folders, files in os.walk(self.engine):
            os.chmod(top, 0o755)
        self.secret = self.outside / "root-only"
        self.secret.write_text(f"model:\n  default: {SECRET}\n  provider: {SECRET}\n", encoding="utf-8")
        self.secret.chmod(0o600)
        self.env = {"PATH": os.environ["PATH"], "HOME": "/root", "HERMES_HOME": str(self.home), "HERMES_DASHBOARD_PYTHON": sys.executable,
                    "PYTHONDONTWRITEBYTECODE": "1", "DATABASE": SECRET}

    def note(self, what: str) -> str:
        """Who started it, and whether it sees what root has in its environment."""
        return f'echo "{what}:$(id -u):$(env | grep -c {SECRET})" >> "{self.notes}"\n'

    def python_note(self, what: str) -> str:
        return (f"import os\nwith open({str(self.notes)!r}, 'a') as f:\n"
                f"    f.write('{what}:%s:%s\\n' % (os.geteuid(), sum({SECRET!r} in v for v in os.environ.values())))\n")

    def command(self, *args, **env) -> subprocess.CompletedProcess:
        path = self.outside / "dashboard.json"
        path.write_text(json.dumps(self.settings), encoding="utf-8")
        return subprocess.run([str(self.engine / "bin" / "hermes-agent-dashboard"), *(args or ("build",)), "--config", str(path)], env={**self.env, **env},
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)

    def pages(self, **env) -> tuple[str, str]:
        done = self.command(**env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return "".join(p.read_text(encoding="utf-8") for p in sorted((self.outside / "pages").glob("*.html"))), done.stderr

    def split(self, make, **cfg) -> list:
        """The two parts, with something else in the place of making the pages."""
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(unroot, "ENGINE", self.engine):
            return unroot.build(config.Config({**self.settings, **cfg}), None, self.outside / "pages", whose.agent_of(self.cfg), make)

    def under(self, folder: Path) -> list:
        return sorted(p.name for p in folder.iterdir())


class WhatTheAgentPutsInTheWay(RootCase):
    def test_a_link_to_a_file_of_root_is_not_read(self):
        (self.home / "config.yaml").unlink()
        (self.home / "config.yaml").symlink_to(self.secret)
        (self.home / "logs").mkdir()
        (self.home / "logs" / "errors.log").symlink_to(self.secret)
        self.built_by_another()
        page, log = self.pages()
        self.assertIn("System overview", page)
        self.assertNotIn(SECRET, page + log)

    def test_a_link_to_the_environment_of_the_build_shows_nothing(self):
        """The part that reads it was root's a moment ago, and what root had in its environment is still in there."""
        (self.home / "logs").mkdir()
        (self.home / "config.yaml").unlink()
        (self.home / "config.yaml").symlink_to("/proc/self/environ")
        (self.home / "logs" / "errors.log").symlink_to("/proc/self/environ")
        self.built_by_another()
        looked = self.outside / "looked"
        looked.touch()
        looked.chmod(0o666)

        def make(cfg, _lang, _out):
            for name in ("config.yaml", "logs/errors.log"):
                try:
                    said = (cfg.home / name).read_bytes().hex()
                except PermissionError:
                    said = "refused"
                with looked.open("a") as f:
                    f.write(said + "\n")
            return []
        self.assertEqual(self.split(make), [])
        self.assertEqual(looked.read_text().split(), ["refused"] * 2)
        page, log = self.pages()
        self.assertNotIn(SECRET, page + log)

    def test_a_system_that_lets_others_look_into_it_ends_the_build(self):
        self.built_by_another()
        self.assertEqual(self.split(lambda *_args: []), [])
        with mock.patch.object(unroot, "open", create=True, side_effect=lambda path, *how: open(os.devnull if "environ" in path else path, *how)), \
                self.assertRaises(SystemExit):
            self.split(lambda *_args: [])

    def test_it_cannot_have_the_rights_of_a_third_user(self):
        """A home of root the agent may write into: whose agent it is, tells who put the file there, not what it leads to."""
        theirs = self.outside / "of-a-third"
        theirs.touch()
        os.chown(theirs, 1234, 1234)
        self.built_by_another()
        os.chown(self.home, 0, AGENT)
        self.home.chmod(0o775)
        (self.home / "state.db").unlink(missing_ok=True)
        (self.home / "state.db").symlink_to(theirs)
        os.chown(self.home / "state.db", AGENT, AGENT, follow_symlinks=False)
        self.assertEqual(whose.agent_of(self.cfg).uid, AGENT)

    def test_a_build_that_hangs_ends_and_the_next_one_can_go(self):
        """A pipe in the place of a file is opened for ever."""
        os.mkfifo(self.home / "pipe")
        self.built_by_another()
        began = time.monotonic()
        with mock.patch.object(unroot, "MOST_SECONDS", 1), self.assertRaises(SystemExit):
            self.split(lambda cfg, _lang, _out: (cfg.home / "pipe").read_bytes())
        self.assertLess(time.monotonic() - began, 20)
        self.pages()
        self.assertTrue((self.outside / "pages" / "index.html").is_file())

    def test_what_it_leaves_running_does_not_hold_the_lock(self):
        self.built_by_another()

        def make(*_args):
            here, there = os.pipe()
            if not os.fork():
                os.setsid()                 # out of reach of what ends the rest
                os.write(there, b".")
                time.sleep(20)
                os._exit(0)
            os.read(here, 1)
            return []
        self.split(make)
        _page, log = self.pages()
        self.assertNotIn("another build holds", log)
        self.assertTrue((self.outside / "pages" / "index.html").is_file())

    def test_nothing_is_written_where_a_link_leads(self):
        target = self.outside / "of-root"
        target.mkdir()
        shutil.rmtree(self.home / "cache")
        (self.home / "cache").symlink_to(target)
        self.built_by_another()
        page, _log = self.pages()
        self.assertIn("System overview", page)
        self.assertEqual(self.under(target), [])

    def test_programs_of_the_agent_run_with_its_rights_and_see_nothing_of_root(self):
        """And so Config, the memory map and git are there again."""
        self.signed_history()
        self.built_by_another()
        page, log = self.pages()
        self.assertEqual(self.started(), {f"{what}:{AGENT}:0" for what in ("hermes", "python", "core", "plugin", "git")})
        self.assertNotIn("Another user than the one", page)
        self.assertIn(f"Hermes runs as uid {AGENT}", log)

    def test_programs_of_the_agent_do_not_see_the_key_and_root_asks_with_it(self):
        self.settings["providers"] = {"primary": {"id": "anthropic", "cost_cache": "anthropic_cost.json"}}
        self.built_by_another()
        page, log = self.pages(ANTHROPIC_ADMIN_KEY=SECRET, HTTPS_PROXY="http://127.0.0.1:9")      # nobody answers there
        self.assertIn("[collector] anthropic_cost", log)
        self.assertNotIn(SECRET, page + log)
        self.assertTrue(self.started())
        self.assertEqual({line.rpartition(":")[2] for line in self.started()}, {"0"})


class WhatRootStillDoes(RootCase):
    def test_the_pages_are_its_own(self):
        self.built_by_another()
        self.pages()
        for name in ("index.html", "connectors.html"):
            self.assertEqual((self.outside / "pages" / name).stat().st_uid, 0)
        self.assertEqual((self.home / "cache" / "dashboard-usage.db").stat().st_uid, AGENT)

    def test_the_command_the_owner_named_runs_as_root_for_two_questions(self):
        cli = script(self.outside / "bin" / "ask", f'echo "$(id -u) ${{HERMES_HOME:-none}} $*" >> "{self.notes}"\nexit 1\n')
        self.settings["paths"]["hermes_cli"] = str(cli)
        self.built_by_another()
        self.pages()
        said = [line for line in self.notes.read_text(encoding="utf-8").splitlines() if line.startswith("0 ")]
        self.assertEqual(sorted(said), ["0 none auth list", "0 none usage --provider openai-codex --json"])

    def test_the_history_root_has_kept_goes_on(self):
        """An earlier version wrote it as root, readable by root only."""
        path = self.home / "cache" / "dashboard-usage.db"
        old = self.answer("openai-codex", "gpt-5.6-terra")
        self.pages_of_before(path)
        self.db("DELETE FROM sessions", "DELETE FROM session_model_usage")
        self.pages()
        self.assertEqual((path.stat().st_uid, stat.S_IMODE(path.stat().st_mode)), (AGENT, 0o600))
        with contextlib.closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT id FROM kept_sessions").fetchall(), [(old,)])

    def pages_of_before(self, path: Path):
        with contextlib.redirect_stderr(io.StringIO()):
            build.build_all(config.Config(self.settings), "en", self.outside / "pages")
        self.built_by_another()
        os.chown(path, 0, 0)

    def test_another_file_of_root_under_that_name_is_not_handed_over(self):
        path = self.home / "cache" / "dashboard-usage.db"
        self.built_by_another()
        for content in (SECRET, "SQLite format 3\0" + SECRET):
            path.unlink(missing_ok=True)
            path.write_text(content, encoding="utf-8")
            path.chmod(0o600)
            page, log = self.pages()
            self.assertEqual((path.stat().st_uid, path.read_text(encoding="utf-8")), (0, content))
            self.assertNotIn(SECRET, page + log)

    def test_the_crontab_of_root_tells_how_often(self):
        tools = script(self.outside / "tools" / "crontab", f'echo "*/20 * * * * {self.engine}/bin/hermes-agent-dashboard build"\n').parent
        self.built_by_another()
        page, _log = self.pages(PATH=f"{tools}:{self.env['PATH']}")
        self.assertIn("every 20 min", page)


class WhereItCannotBeDone(RootCase):
    def test_a_dashboard_the_agent_cannot_read(self):
        """The pages come as in v0.21.2, and the log says what to do."""
        self.engine.chmod(0o700)
        self.built_by_another()
        page, log = self.pages()
        self.assertIn("System overview", page)
        self.assertIn("/opt for example", log)
        self.assertEqual(self.started(), set())

    def out_of_reach(self) -> tuple[Path, Path]:
        """Hermes runs in Docker and its folder lies in /root: the container gets there, a user of the host with that number does not."""
        closed = self.outside / "closed"
        closed.mkdir()
        closed.chmod(0o700)
        self.built_by_another()
        home = closed / "hermes"
        self.home.rename(home)
        self.addCleanup(home.rename, self.home)
        self.env["HERMES_HOME"] = str(home)
        return closed, home

    def test_a_folder_of_the_agent_that_its_user_does_not_get_to(self):
        """No empty page in the place of the last good one, and the log names the folder that is in the way."""
        self.answer("openai-codex", "gpt-5.6-terra")
        closed, home = self.out_of_reach()
        page = self.outside / "pages" / "index.html"
        page.parent.mkdir(exist_ok=True)
        page.write_text("the last good one", encoding="utf-8")
        done = self.command()
        self.assertNotEqual(done.returncode, 0, done.stderr)
        self.assertEqual(page.read_text(encoding="utf-8"), "the last good one")
        self.assertIn(f"{closed} is closed to uid {AGENT}", done.stderr)
        self.assertNotIn("chown", done.stderr)          # the files are the agent's already
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(self.started(), set())
        closed.chmod(0o711)
        shown, log = self.pages()
        self.assertIn("gpt-5.6-terra", shown)
        self.assertNotIn("is closed to", log)

    def test_the_agent_cannot_make_root_do_it_alone_by_closing_its_folder(self):
        (self.home / "config.yaml").unlink()
        (self.home / "config.yaml").symlink_to(self.secret)
        self.built_by_another()
        self.home.chmod(0)
        self.addCleanup(self.home.chmod, 0o755)
        done = self.command()
        self.assertNotEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"{self.home} is closed to uid {AGENT}", done.stderr)
        self.assertNotIn(SECRET, done.stderr)
        self.assertEqual([p for p in self.under(self.outside / "pages") if p.endswith(".html")], [])

    def test_files_of_root_among_those_of_the_agent_are_named(self):
        """Somebody has started Hermes as root once. The page has a dash, and the log says why."""
        self.answer("openai-codex", "gpt-5.6-terra")
        (self.home / "logs").mkdir()
        (self.home / "logs" / "agent.log").write_text("2026-12-31 10:00:00,000 INFO stt: Transcribed 3 s\n", encoding="utf-8")
        (self.home / "dashboard").mkdir()
        (self.home / "dashboard" / "budgets.env").write_text("HERMES_DASHBOARD_QUOTA_ALERT_PCT=33\n", encoding="utf-8")
        self.built_by_another()
        _page, log = self.pages()
        self.assertNotIn("[access]", log)

        def of_root(name):
            os.chown(self.home / name, 0, 0)
            (self.home / name).chmod(0o700 if name == "logs" else 0o600)
        of_root("logs")
        page, log = self.pages()
        self.assertRegex(page, r"(?s)STT · speech · log.{0,200}>—<")           # and the rest of Usage is there
        self.assertIn(f"[access] {self.home / 'logs'} cannot be read", log)
        closed = ("state.db", "config.yaml", "logs", "dashboard/budgets.env")
        for name in closed:
            of_root(name)
        page, log = self.pages()
        self.assertIn("approval setting unknown", page)
        self.assertNotIn("written at once", page)
        self.assertEqual([line.split(" cannot be read")[0] for line in log.splitlines() if line.startswith("[access]")],
                         [f"[access] {self.home / name}" for name in closed])
        self.assertNotIn("hermes config check", log)            # the file is not broken

    def test_no_command_for_a_link_of_the_agent(self):
        """`chown` goes where the link leads: root would give a folder of its own away."""
        target = self.outside / "of-root"
        target.mkdir()
        shutil.rmtree(self.home / "cache")
        (self.home / "cache").symlink_to(target)
        self.built_by_another()
        _page, log = self.pages()
        said = next(line for line in log.splitlines() if "nothing can be kept" in line)
        self.assertNotIn("As root", said)

    def test_the_name_of_a_folder_is_no_command(self):
        """The owner copies what the log says into a shell of root."""
        self.home.chmod(0o755)
        odd = self.outside / "a $(touch evil) b"
        self.built_by_another()
        shutil.rmtree(self.home / "cache")
        os.chown(self.home, 0, 0)
        self.home.rename(odd)
        self.addCleanup(odd.rename, self.home)
        self.env["HERMES_HOME"] = str(odd)
        _page, log = self.pages()
        advice = next(line for line in log.splitlines() if "nothing can be kept" in line).partition("As root: ")[2]
        subprocess.run(["sh", "-c", advice], check=True, cwd=self.outside)
        self.assertFalse((self.outside / "evil").exists())
        self.assertEqual((odd / "cache").stat().st_uid, AGENT)

    def test_a_settings_file_the_agent_cannot_read(self):
        """Root has read it. The program that makes Config has not, and Config must not vanish for that."""
        self.built_by_another()
        closed = self.outside / "of-root"
        closed.mkdir(mode=0o700)
        path = closed / "dashboard.json"
        path.write_text(json.dumps(self.settings), encoding="utf-8")
        done = subprocess.run([str(self.engine / "bin" / "hermes-agent-dashboard"), "build", "--config", str(path)], env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"[access] {path} cannot be read", done.stderr)
        self.assertNotIn("hermes-agent-dashboard: cannot read", done.stderr)

    def test_the_last_answers_of_the_providers_go_on(self):
        """An earlier build by root left them, and Hermes does not answer this time."""
        path = self.home / "cache" / "provider-status.json"
        provider_status.save(path, {"openai-codex": {"asked_at": 1, "silent_at": 77}})
        self.built_by_another()
        os.chown(path, 0, 0)
        path.chmod(0o600)
        self.pages()
        self.assertEqual(path.stat().st_uid, AGENT)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["providers"]["openai-codex"]["silent_at"], 77)

    def test_the_command_that_makes_a_cache_works(self):
        """In Docker the home may belong to root, and there is no cache yet."""
        self.built_by_another()
        shutil.rmtree(self.home / "cache")
        os.chown(self.home, 0, 0)
        _page, log = self.pages()
        advice = next(line for line in log.splitlines() if "nothing can be kept" in line).partition("As root: ")[2]
        subprocess.run(shlex.split(advice), check=True)
        _page, log = self.pages()
        self.assertNotIn("nothing can be kept", log)
        self.assertTrue((self.home / "cache" / "dashboard-usage.db").is_file())

    def test_a_builder_who_is_neither_root_nor_the_agent(self):
        """He gets nothing out of a folder that is closed to him, and leaves the last page alone."""
        self.built_by_another()
        self.home.chmod(0o700)
        pages, settings_file = self.outside / "pages", self.outside / "dashboard.json"
        pages.mkdir(exist_ok=True)
        (pages / "index.html").write_text("the last good one", encoding="utf-8")
        os.chown(pages, 1234, 1234)
        settings_file.write_text(json.dumps(self.settings), encoding="utf-8")

        def become_him():
            os.setgroups([])
            os.setgid(1234)
            os.setuid(1234)
        done = subprocess.run([str(self.engine / "bin" / "hermes-agent-dashboard"), "build", "--config", str(settings_file)], env=self.env,
                              preexec_fn=become_him, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"{self.home} is closed to uid 1234", done.stderr)
        self.assertEqual((pages / "index.html").read_text(encoding="utf-8"), "the last good one")

    def test_the_quota_says_it_too(self):
        closed, _home = self.out_of_reach()
        done = subprocess.run([sys.executable, str(self.engine / "hermes_dashboard" / "collectors" / "codex_quota.py")], env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertIn(f"{closed} is closed to uid {AGENT}", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_the_quota_with_a_command_of_the_owner(self):
        """Its answer needs no home: the alert goes out, only the file for the page cannot be written."""
        words = json.dumps({"windows": [{"label": "Session", "used_percent": 95, "resets_at": None}]})
        cli = script(self.outside / "bin" / "ask", f"echo '{words}'\n")
        closed, _home = self.out_of_reach()

        def quota(*mode):
            return subprocess.run([sys.executable, str(self.engine / "hermes_dashboard" / "collectors" / "codex_quota.py"), *mode],
                                  env={**self.env, "HERMES_DASHBOARD_HERMES_CLI": str(cli)}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertIn("almost exhausted", quota("--alert").stdout)
        done = quota()
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"{closed} is closed to uid {AGENT}", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_pages_in_the_folder_of_the_agent_are_written_by_the_agent(self):
        self.settings["paths"]["out_dir"] = str(self.home / "public")
        self.built_by_another()
        done = self.command()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.home / "public" / "index.html").stat().st_uid, AGENT)
        self.assertRegex(done.stderr, "wrote .*index.html")

    def test_the_agent_cannot_make_root_do_it_alone(self):
        """It has the pages in its folder and takes the right to write away, from itself or by a link to a folder of root."""
        out, of_root = self.home / "public", self.outside / "of-root"
        self.settings["paths"]["out_dir"] = str(out)
        (self.home / "config.yaml").unlink()
        (self.home / "config.yaml").symlink_to(self.secret)
        self.built_by_another()
        of_root.mkdir()

        def closed():
            out.mkdir(mode=0o555)
            os.chown(out, AGENT, AGENT)
        for what, put in (("closed", closed), ("a link", lambda: out.symlink_to(of_root)), ("a folder of root", out.mkdir)):
            with self.subTest(what):
                put()
                done = self.command()
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(f"chown -R {AGENT}:{AGENT} {out}", done.stderr)
                self.assertNotIn(SECRET, done.stderr)
                self.assertEqual((self.under(out), self.under(of_root), self.started()), ([], [], set()))
            out.unlink() if out.is_symlink() else out.rmdir()

    def test_a_link_of_the_agent_in_the_middle_of_the_way_is_seen(self):
        """A link of root leads to one of the agent, and that one to a folder of root: both ends look safe, and the agent turns the middle."""
        of_root, middle, pages = self.outside / "of-root", self.home / "middle", self.outside / "pages"
        of_root.mkdir()
        middle.symlink_to(of_root)
        if pages.exists():
            pages.rmdir()
        pages.symlink_to(middle)
        self.built_by_another()
        os.chown(middle, AGENT, AGENT, follow_symlinks=False)
        self.assertNotEqual(self.command().returncode, 0)
        self.assertEqual(self.under(of_root), [])

    def test_the_way_is_the_one_the_system_goes(self):
        """`..` after a link is the folder above the place it leads to, and a folder open to all is safe above a file only."""
        agent = whose.Agent(AGENT, AGENT, "/", "somebody", frozenset({AGENT}))
        tmp, deep, pages = self.outside / "tmp", self.outside / "a" / "deep", self.outside / "link"
        tmp.mkdir()
        tmp.chmod(0o1777)
        deep.mkdir(parents=True)
        (self.outside / "a" / "of-root").mkdir()
        (tmp / "turned").symlink_to(deep)
        os.chown(tmp / "turned", AGENT, AGENT, follow_symlinks=False)
        (tmp / "of-root").mkdir()
        for leads_to, turned in ((f"{tmp}/turned/../of-root", True), ("tmp/turned/../of-root", True), (str(tmp), True), (f"{tmp}/of-root", False),
                                 ("a/deep/../of-root", False)):
            with self.subTest(leads_to):
                pages.symlink_to(leads_to)
                self.assertEqual(whose.can_change(pages, agent), turned)
                self.assertEqual(bool(whose.changeable(pages)), turned)
                pages.unlink()
        pages.symlink_to("link")
        self.assertFalse(whose.can_change(pages, agent))        # to itself: the look at it has an end

    def test_somebody_quicker_than_the_folder_of_the_pages(self):
        """The folder is not there yet, and lies where everybody may make one."""
        tmp, of_root = self.outside / "tmp", self.outside / "of-root"
        tmp.mkdir()
        tmp.chmod(0o1777)
        of_root.mkdir()
        self.settings["paths"]["out_dir"] = str(tmp / "pages")
        self.built_by_another()

        def quick():
            (tmp / "pages").mkdir()
            os.chown(tmp / "pages", AGENT, AGENT)
            return ""
        with mock.patch.object(unroot, "_own_crontab", quick), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            unroot.build(config.Config(self.settings), None, tmp / "pages", whose.agent_of(self.cfg), lambda *_args: [])
        self.assertEqual(self.under(tmp / "pages"), [])

    def test_the_build_gets_none_of_the_groups_this_system_has_for_the_user(self):
        """The user of a container may only share its number with one who is in `adm` or `docker` here."""
        self.built_by_another()
        looked = self.outside / "looked"
        looked.touch()
        looked.chmod(0o666)

        def make(*_args):
            looked.write_text(" ".join(map(str, os.getgroups())), encoding="utf-8")
            return []
        with mock.patch("pwd.getpwuid", return_value=mock.Mock(pw_gid=AGENT, pw_dir="/", pw_name="somebody")), \
                mock.patch("os.getgrouplist", return_value=[AGENT, 4242, 0]):
            self.assertEqual(whose.agent_of(self.cfg).groups, {AGENT, 4242, 0})
            self.split(make)
        self.assertIn(looked.read_text(encoding="utf-8"), ("", str(AGENT)))

    def test_a_folder_a_group_of_the_agent_may_write_into_is_the_agents(self):
        pages = self.outside / "pages"
        pages.mkdir(exist_ok=True)
        os.chown(pages, 0, 4242)
        pages.chmod(0o775)
        for group in (4242, 0):         # that of root as well
            os.chown(pages, 0, group)
            for groups, may in ({AGENT}, False), ({AGENT, group}, True):
                self.assertEqual(whose.can_change(pages, whose.Agent(AGENT, AGENT, "/", "somebody", frozenset(groups))), may)

    def test_rights_that_cannot_be_given_up_end_the_build(self):
        self.built_by_another()
        with mock.patch("os.setuid"), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            unroot.build(config.Config(self.settings), None, self.outside / "pages", whose.agent_of(self.cfg), build._make)
        self.assertEqual([p for p in self.under(self.outside / "pages") if p.endswith(".html")], [])
        self.assertEqual(self.started(), set())

    def test_the_settings_page_is_not_served_by_root(self):
        path = self.outside / "dashboard.json"
        path.write_text("{}", encoding="utf-8")
        self.built_by_another()
        with mock.patch.object(settings, "ThreadingHTTPServer") as server, self.assertRaises(SystemExit) as end:
            settings.main(["--config", str(path)])
        server.assert_not_called()
        self.assertIn(f"uid {AGENT}", str(end.exception))

    def test_an_agent_of_root_is_as_before(self):
        page, log = self.pages()
        self.assertNotIn("[owner]", log)
        self.assertEqual({line.split(":")[1] for line in self.started()}, {"0"})


class TheAlertOfTheQuota(RootCase):
    def test_it_writes_with_the_rights_of_the_agent(self):
        target = self.outside / "of-root"
        target.mkdir()
        shutil.rmtree(self.home / "cache")
        (self.home / "cache").symlink_to(target)
        words = json.dumps({"windows": [{"label": "Session", "used_percent": 10, "resets_at": None}]})
        cli = script(self.outside / "bin" / "ask", f"echo '{words}'\n")
        self.built_by_another()
        self.quota(HERMES_DASHBOARD_HERMES_CLI=str(cli))
        self.assertEqual(self.under(target), [])
        (self.home / "cache").unlink()
        (self.home / "cache").mkdir()
        os.chown(self.home / "cache", AGENT, AGENT)
        done = self.quota(HERMES_DASHBOARD_HERMES_CLI=str(cli))
        path = self.home / "cache" / "codex_quota.json"
        self.assertTrue(path.is_file(), done.stderr)
        self.assertEqual((path.stat().st_uid, json.loads(path.read_text())["windows"][0]["remaining_percent"]), (AGENT, 90))

    def quota(self, **env) -> subprocess.CompletedProcess:
        return subprocess.run(self.program(), env={**self.env, **env}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def program(self) -> list:
        return [sys.executable, str(self.engine / "hermes_dashboard" / "collectors" / "codex_quota.py")]

    def test_a_program_of_the_agent_has_no_terminal_of_root(self):
        """Who has it can type into the shell of root, which reads it when the command is over."""
        script(self.home / "hermes-agent" / "venv" / "bin" / "hermes",
               f'if (exec 3</dev/tty) 2>/dev/null; then echo "tty:$(id -u):0"; else echo "none:$(id -u):0"; fi >> "{self.notes}"\nexit 1\n')
        self.built_by_another()
        import pty
        pid, screen = pty.fork()
        if not pid:                             # as a shell does: the command leads a group of its own
            code = 1
            try:
                with open("/dev/tty", "rb"):    # there is one to take
                    subprocess.run(self.program(), env=self.env, preexec_fn=os.setpgrp, timeout=60)
                    code = 0
            finally:
                os._exit(code)
        said = b""
        with contextlib.suppress(OSError):      # Linux says so when the other end is gone
            while got := os.read(screen, 4096):
                said += got
        self.assertEqual(os.waitpid(pid, 0)[1], 0, said)
        self.assertEqual(set(self.notes.read_text(encoding="utf-8").split()), {f"none:{AGENT}:0"}, said)


@unittest.skipUnless(hasattr(socket, "send_fds"), "POSIX only")
class WhatTheChildMayAskFor(unittest.TestCase):
    """The child works among the files of the agent. If one of them takes it over, root still does four things and no fifth."""

    def setUp(self):
        self.out = scratch.folder("hd-out-")
        self.cfg = config.Config({"i18n": {"default": "en", "languages": ["en"]}})
        self.cfg.home = scratch.folder("hd-home-")

    def served(self, *said, raw: bytes | None = None, cli="/bin/hermes", by_root=True, first="ready", last="done"):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)

        def child():
            line = unroot.Line(theirs)
            with contextlib.suppress(OSError):
                if first:
                    line.say({"what": first})
                if raw is not None:
                    theirs.sendall(raw)
                for head, body in said:
                    line.say(head, body)
                if last:
                    line.say({"what": last})
                theirs.shutdown(socket.SHUT_WR)
        speaker = threading.Thread(target=child, daemon=True)
        speaker.start()
        self.addCleanup(theirs.close)
        return unroot._serve(self.cfg, unroot.Line(ours), self.out, cli, {"index.html"}, by_root, os.getuid())

    def test_only_the_first_word_can_lead_to_the_old_way(self):
        """Later it has seen files of the agent, and an old way at its wish would give all of root back."""
        with self.assertRaises(unroot.Impossible):
            self.served(first="impossible")
        with self.assertRaises(unroot.Refused):
            self.served(({"what": "impossible", "why": "x"}, b""))
        with self.assertRaises(unroot.Refused):
            self.served(({"what": "page", "name": "index.html"}, b"x"), first=None)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_an_end_without_a_last_word_is_a_failure(self):
        self.assertIsNone(self.served(({"what": "page", "name": "index.html"}, b"x"), last=None))
        self.assertIsNone(self.served(first=None, last=None))

    def test_a_page_goes_into_the_folder_under_a_name_of_ours(self):
        self.assertEqual(self.served(({"what": "page", "name": "index.html"}, b"<p>")), [self.out / "index.html"])
        self.assertEqual((self.out / "index.html").read_bytes(), b"<p>")

    def test_no_other_file_is_written(self):
        for name in ("../index.html", "/etc/cron.d/x", "other.html", "index.html/../x", "", None, ["index.html"]):
            with self.subTest(name), self.assertRaises((unroot.Refused, TypeError)):
                self.served(({"what": "page", "name": name}, b"x"))
        with self.assertRaises(unroot.Refused):         # the child writes itself then, and root nothing at all
            self.served(({"what": "page", "name": "index.html"}, b"x"), by_root=False)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_no_other_command_is_run(self):
        with mock.patch.object(provider_status, "_ask") as run:
            for args in (["auth", "add"], ["auth list"], ["usage", "--provider", "x;id", "--json"], ["usage", "--provider", "--json", "--json"], [],
                         ["auth", "list", "x"], "auth list", None, ["usage", "--provider", ["x"], "--json"]):
                with self.subTest(args), self.assertRaises(unroot.Refused):
                    self.served(({"what": "hermes", "args": args}, b""))
            with self.assertRaises(unroot.Refused):
                self.served(({"what": "hermes", "args": ["auth", "list"]}, b""), cli=None)
            run.assert_not_called()
            run.return_value = (0, "words", "")
            self.served(({"what": "hermes", "args": ["usage", "--provider", "openai-codex", "--json"]}, b""))
            run.assert_called_once()

    def test_what_is_no_question_ends_it(self):
        for raw in (b"\xff\xff\xff\xff", b"\0\0\0\2[]", b"\0\0\0\2{}", b'\0\0\0\x0b{"size":-1}', b'\0\0\0\x0d{"size":true}', b"\0\0\0\4nope", b"\0\0\0\x09abc"):
            with self.subTest(raw), self.assertRaises((unroot.Refused, ValueError, EOFError)):
                self.served(raw=raw)
        with self.assertRaises(unroot.Refused):
            self.served(({"what": "shell"}, b""))
        with self.assertRaises(unroot.Refused):
            self.served(*[({"what": "page", "name": "index.html"}, b"")] * (unroot.MOST_ASKED + 1))

    def test_a_link_is_not_handed_over(self):
        """The name is right and what it leads to looks right too, but it is not the file root has left there."""
        real = self.out / "of-root.db"
        real.write_bytes(b"SQLite format 3\0 CREATE TABLE kept_sessions")
        self.cfg.cache.mkdir()
        (self.cfg.cache / "dashboard-usage.db").symlink_to(real)
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        def given(agent_uid=os.getuid()):
            unroot._hand_over(self.cfg, unroot.Line(ours), "dashboard-usage.db", agent_uid)
            return unroot.Line(theirs).hear()[0]["given"]
        self.assertFalse(given())
        (self.cfg.cache / "dashboard-usage.db").unlink()
        os.link(real, self.cfg.cache / "dashboard-usage.db")
        self.assertFalse(given())
        real.unlink()                           # now it is the only name of the file, and that one is handed over
        self.assertFalse(given(os.getuid() + 1))        # but not from a folder of somebody else: the cache of an agent of root's own
        self.assertTrue(given())


class TheBillOfRoot(unittest.TestCase):
    def test_the_answer_is_kept_and_no_answer_keeps_the_last_one(self):
        cfg = config.Config({"providers": {"primary": {"id": "anthropic"}}})
        cfg.home = scratch.folder("hd-bill-")
        cfg.cache.mkdir()
        self.addCleanup(config.set_current, common.current())
        config.set_current(cfg)
        said = [b'{"daily": [1]}', b""]
        cfg.bill = lambda: said.pop(0)
        for _turn in range(2):
            with mock.patch.object(build.subprocess, "run") as run, mock.patch.object(provider_status, "refresh"), contextlib.redirect_stderr(io.StringIO()):
                build.run_collectors(cfg)
            run.assert_not_called()             # without the key the collector would put an old export in its place
            self.assertEqual((cfg.cache / "anthropic_cost.json").read_bytes(), b'{"daily": [1]}')


if __name__ == "__main__":
    unittest.main()
