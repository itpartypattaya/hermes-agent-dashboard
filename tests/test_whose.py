"""A build by another user than the one Hermes runs as starts nothing that user can change.

Root builds the pages, Hermes lives under a name of its own, in Docker for example: whatever the build started from the
home of the agent would run as root, and the agent writes there. Everything that could be started leaves a note when it
is; the test builds the pages and looks for notes. The files are real. Only who builds is said by the test, because a test
cannot become root; started by root (`sudo python -m unittest tests.test_whose`) it hands the home over instead.
"""
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

import scratch
import hermes_words  # noqa: F401 — switches the real `hermes` of this machine off
from hermes_dashboard import build, common, gen_connectors, i18n, provider_status, settings, whose
from hermes_dashboard.config import load_config
from test_other_setups import SetupCase, text

POSIX = os.name == "posix"
AGENT = 10000           # the user of Hermes in its Docker image


def script(path: Path, lines: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + lines, encoding="utf-8")
    path.chmod(0o755)
    return path


@unittest.skipUnless(POSIX, "files have an owner of this kind on POSIX only")
class AnotherUserCase(SetupCase):
    """A home in which everything a build may start notes that it was started."""

    def setUp(self):
        super().setUp()
        self.tables()
        os.environ.pop("HERMES_DASHBOARD_HERMES_CLI", None)
        self.outside = scratch.folder("hd-outside-")
        self.notes = self.outside / "notes"
        self.notes.touch()
        self.yaml("model:\n  default: gpt-5.6-terra\n  provider: openai-codex\n")
        (self.home / "memory_store.db").touch()
        venv = self.home / "hermes-agent" / "venv" / "bin"
        script(venv / "hermes", self.note("hermes") + "exit 1\n")
        script(venv / "python", self.note("python") + f'exec "{sys.executable}" "$@"\n')
        core = self.home / "hermes-agent" / "hermes_cli"
        core.mkdir()
        (core / "__init__.py").touch()
        (venv.parent / "lib").mkdir()
        (venv.parent / "pyvenv.cfg").touch()
        (core / "config.py").write_text(self.python_note("core") + "DEFAULT_CONFIG = {'model': ''}\n", encoding="utf-8")
        plugin = self.home / "plugins" / "holographic"
        plugin.mkdir(parents=True)
        (plugin / "memory_map.py").write_text(self.python_note("plugin"), encoding="utf-8")
        self.settings = {"paths": {"venv_python": str(venv / "python"), "out_dir": str(self.outside / "pages")},
                         "i18n": {"default": "en", "languages": ["en"]}, "security": {"shield_file": "SHIELD.md"},
                         "views": {"memory_map": True}, "memory_map": {"plugin_dir": "plugins/holographic", "python": sys.executable}}
        self.use(self.settings)

    def note(self, what: str) -> str:
        return f'echo {what} >> "{self.notes}"\n'

    def python_note(self, what: str) -> str:
        return f"with open({str(self.notes)!r}, 'a') as f:\n    f.write({what!r} + '\\n')\n"

    def started(self) -> set:
        return set(self.notes.read_text(encoding="utf-8").split())

    def built_by_another(self):
        """From here on the one who builds is not the one the home belongs to."""
        if os.geteuid() == 0:
            for top, _dirs, files in os.walk(self.home):
                for path in (top, *(os.path.join(top, f) for f in files)):
                    os.chown(path, AGENT, AGENT, follow_symlinks=False)
            return
        who = mock.patch("os.geteuid", return_value=os.geteuid() + 1)
        who.start()
        self.addCleanup(who.stop)

    def build(self) -> tuple[str, str]:
        """(the page, the log)"""
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            build.build_all(self.cfg, "en", self.outside / "pages")
        return (self.outside / "pages" / "index.html").read_text(encoding="utf-8"), log.getvalue()

    def signed_history(self):
        """A repository whose own settings name the program that checks signatures: `git log` starts it."""
        checker = script(self.home / "checker", self.note("git"))

        def git(*args, **more):
            return subprocess.run(["git", "-C", str(self.home), *args], check=True, capture_output=True, text=True, **more).stdout.strip()
        git("init", "-q")
        tree = git("write-tree")
        commit = git("hash-object", "-t", "commit", "-w", "--stdin", input=(
            f"tree {tree}\nauthor A <a@example.com> 86400000 +0000\ncommitter A <a@example.com> 86400000 +0000\n"
            "gpgsig -----BEGIN PGP SIGNATURE-----\n \n aaaa\n -----END PGP SIGNATURE-----\n\nfirst\n"))
        git("update-ref", "HEAD", commit)
        git("config", "log.showSignature", "true")
        git("config", "gpg.program", str(checker))


class NothingOfTheAgentIsStarted(AnotherUserCase):
    def test_the_home_of_the_builder_is_asked_as_before(self):
        """Also the proof that the notes below would be there."""
        self.signed_history()
        _page, log = self.build()
        self.assertEqual(self.started(), {"hermes", "python", "core", "plugin", "git"})
        self.assertNotIn("[owner]", log)

    def test_nothing_from_the_home_of_another_user_is_started(self):
        self.signed_history()
        self.built_by_another()
        page, log = self.build()
        self.assertEqual(self.started(), set())
        self.assertIn("System overview", page)          # and the page is there
        self.assertIn("[owner]", log)
        self.assertIn(str(self.home), log)

    def test_the_page_says_why_config_and_the_memory_map_are_missing(self):
        self.built_by_another()
        page, _log = self.build()
        self.assertEqual(text(page).count("Another user than the one who builds these pages"), 2)

    def test_a_page_the_agent_left_in_its_cache_is_not_shown(self):
        """The last good Config page is put into the new one as it is, scripts included."""
        self.use({**self.settings, "paths": {**self.settings["paths"], "venv_python": ""}})
        (self.home / "cache" / "config-map.en.html").write_text("<script>planted()</script>", encoding="utf-8")
        self.built_by_another()
        page, _log = self.build()
        self.assertNotIn("planted()", page)

    def test_the_python_of_the_agent_does_not_read_config_yaml_either(self):
        self.built_by_another()
        with mock.patch.object(gen_connectors, "read_yaml", side_effect=ImportError), contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(gen_connectors.load_yaml_config())
        self.assertEqual(self.started(), set())

    def test_a_home_whose_folder_belongs_to_the_builder_and_whose_files_do_not(self):
        """Docker makes the folder as root, Hermes writes into it under its own name."""
        if os.geteuid() != 0:
            self.skipTest("needs root")
        self.built_by_another()
        os.chown(self.home, 0, 0)
        self.build()
        self.assertEqual(self.started(), set())

    def test_a_home_of_root_that_a_group_may_write_into(self):
        if os.geteuid() != 0:
            self.skipTest("needs root")
        os.chown(self.home, 0, AGENT)
        self.home.chmod(0o770)
        self.build()
        self.assertEqual(self.started(), set())

    def test_a_home_of_root_with_a_program_of_the_agent_deep_inside(self):
        """Everything one sees at the top is root's; each of these alone is enough to be run as root."""
        if os.geteuid() != 0:
            self.skipTest("needs root")
        self.signed_history()
        for name in ("hermes-agent/venv/bin", "hermes-agent/venv/pyvenv.cfg", "hermes-agent/venv/lib", "hermes-agent/hermes_cli",
                     "hermes-agent/hermes_cli/__init__.py", "plugins/holographic", "plugins/holographic/memory_map.py", ".git/config"):
            with self.subTest(name):
                os.chown(self.home / name, AGENT, AGENT)
                self.build()
                self.assertEqual(self.started(), set())
                os.chown(self.home / name, 0, 0)

    def test_the_same_for_a_builder_who_is_not_root(self):
        """A home of root everybody may read, one program in it of the agent, the pages built by a third."""
        if os.geteuid() != 0:
            self.skipTest("needs root")
        os.chown(self.home / "hermes-agent/venv/bin/python", AGENT, AGENT)
        with mock.patch("os.geteuid", return_value=AGENT + 1):
            self.assertEqual(whose.other_agent(self.cfg), self.home / "hermes-agent/venv/bin/python")
        os.chown(self.home / "hermes-agent/venv/bin/python", 0, 0)
        with mock.patch("os.geteuid", return_value=AGENT + 1):
            self.assertIsNone(whose.other_agent(self.cfg))

    def test_a_group_nobody_is_in_takes_nothing_from_a_root_who_runs_hermes_himself(self):
        """Debian: /usr/local belongs to root:staff, open to the group, and the installer of Hermes puts `hermes` there for root."""
        if os.geteuid() != 0:
            self.skipTest("needs root")
        import grp
        import pwd
        used = {u.pw_gid for u in pwd.getpwall()}
        empty = next(g.gr_gid for g in grp.getgrall() if not g.gr_mem and g.gr_gid not in used)
        folder = script(self.outside / "local" / "hermes", self.note("named")).parent
        os.chown(folder, 0, empty)
        folder.chmod(0o2775)
        self.use({**self.settings, "paths": {**self.settings["paths"], "hermes_cli": str(folder / "hermes")}})
        self.build()
        self.assertIn("named", self.started())
        os.chown(folder, 0, AGENT)              # and a group of the container
        self.notes.write_text("", encoding="utf-8")
        _page, log = self.build()
        self.assertNotIn("named", self.started())
        self.assertIn(f"another user can change {folder}", log)

    def test_a_sticky_home_is_still_one_the_agent_can_write_into(self):
        if os.geteuid() != 0:
            self.skipTest("needs root")
        os.chown(self.home, 0, AGENT)
        self.home.chmod(0o1770)
        self.build()
        self.assertEqual(self.started(), set())

    def test_a_relative_path_means_the_folder_the_build_was_started_in(self):
        """As before: for the Python of the agent and for a cost export named by a variable."""
        before = os.getcwd()
        os.chdir(self.outside)
        self.addCleanup(os.chdir, before)
        python = os.path.relpath(self.settings["paths"]["venv_python"])
        self.use({**self.settings, "paths": {**self.settings["paths"], "venv_python": python},
                  "providers": {"paid": [{"id": "anthropic", "cost_cache": "cache/anthropic_cost.json"}]}})
        (self.outside / "bill.csv").write_text(f"usage_date_utc,cost_usd\n{datetime.now(timezone.utc):%Y-%m-%d},1.25\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"HERMES_DASHBOARD_ANTHROPIC_COST_CSV": "bill.csv"}):
            self.build()
        self.assertIn("core", self.started())
        self.assertIn("1.25", (self.home / "cache" / "anthropic_cost.json").read_text(encoding="utf-8"))

    def test_a_venv_of_another_user_outside_the_home(self):
        if os.geteuid() != 0:
            self.skipTest("needs root")
        python = script(self.outside / "venv" / "python", self.note("python"))
        os.chown(python.parent, AGENT, AGENT)
        self.use({**self.settings, "paths": {**self.settings["paths"], "venv_python": str(python)}})
        self.build()
        self.assertNotIn("python", self.started())


class TheCommandTheOwnerNamed(AnotherUserCase):
    """`docker exec`, or a script that changes to the user of the agent: the way to have the quota all the same."""

    def test_it_is_asked_without_the_home_of_the_agent(self):
        """Hermes loads the plugins of the home it is given: started by root with this one, it would run them as root."""
        self.use({**self.settings, "paths": {**self.settings["paths"], "hermes_cli": "/usr/bin/env"}})
        self.built_by_another()
        self.assertEqual(provider_status.command(self.cfg), "/usr/bin/env")
        code, said, _err = provider_status._ask(self.cfg, "/usr/bin/env")
        self.assertEqual(code, 0)
        self.assertIn("PATH=", said)
        self.assertNotIn("HERMES_HOME", said)
        self.assertNotIn(str(self.home), said)

    def test_it_is_not_asked_if_the_agent_can_change_it(self):
        self.use({**self.settings, "paths": {**self.settings["paths"], "hermes_cli": str(self.home / "hermes-agent/venv/bin/hermes")}})
        self.built_by_another()
        _page, log = self.build()
        self.assertEqual(self.started(), set())
        self.assertRegex(log, r"venv/bin/hermes is not asked: another user can change ")

    def test_root_starts_none_another_user_can_change_even_for_an_agent_of_its_own(self):
        if os.geteuid() != 0:
            self.skipTest("needs root")
        cli = script(self.outside / "bin" / "hermes", self.note("hermes"))
        os.chown(cli, AGENT, AGENT)
        self.use({**self.settings, "paths": {**self.settings["paths"], "hermes_cli": str(cli)}})
        self.build()
        self.assertNotIn("hermes", self.started())

    def test_a_link_of_the_builder_to_a_file_of_the_agent_is_a_file_of_the_agent(self):
        if os.geteuid() != 0:
            self.skipTest("needs root")
        link = self.outside / "hermes"
        link.symlink_to(self.home / "hermes-agent/venv/bin/hermes")
        self.use({**self.settings, "paths": {**self.settings["paths"], "hermes_cli": str(link)}})
        self.built_by_another()
        self.build()
        self.assertEqual(self.started(), set())


class TheBudgetFile(AnotherUserCase):
    LINES = "LD_PRELOAD=/tmp/evil.so\nHERMES_DASHBOARD_HERMES_CLI=/tmp/evil\nPYTHONINSPECT=1\nNODE_OPTIONS=1\nCODEX_WEEKLY_INPUT_BUDGET=25000000  # tokens\n"

    def setUp(self):
        super().setUp()
        (self.home / "dashboard").mkdir()
        (self.home / "dashboard" / "budgets.env").write_text(self.LINES, encoding="utf-8")

    def test_that_of_another_user_brings_numbers_and_nothing_else(self):
        """The programs a build starts obey such variables: LD_PRELOAD is a program of its own."""
        self.built_by_another()
        _page, log = self.build()
        for name in ("LD_PRELOAD", "HERMES_DASHBOARD_HERMES_CLI", "PYTHONINSPECT", "NODE_OPTIONS"):
            self.assertNotIn(name, os.environ)
            self.assertIn(name, log)
        self.assertEqual(os.environ.get("CODEX_WEEKLY_INPUT_BUDGET"), "25000000")
        self.assertNotIn("evil", log)

    def test_it_does_not_switch_on_what_the_owner_switched_off(self):
        """The variable goes before the setting, and the file is where the agent can write one."""
        (self.home / "dashboard" / "budgets.env").write_text(
            f"HERMES_DASHBOARD_HERMES_CLI={self.home}/hermes-agent/venv/bin/hermes\n", encoding="utf-8")
        self.use({**self.settings, "paths": {**self.settings["paths"], "hermes_cli": "off"}})
        self.built_by_another()
        self.build()
        self.assertEqual(self.started(), set())
        self.assertEqual(provider_status.command(self.cfg), "")

    def test_the_file_alone_belongs_to_the_agent(self):
        if os.geteuid() != 0:
            self.skipTest("needs root")
        os.chown(self.home / "dashboard", AGENT, AGENT)
        self.build()
        self.assertNotIn("LD_PRELOAD", os.environ)
        self.assertEqual(os.environ.get("CODEX_WEEKLY_INPUT_BUDGET"), "25000000")

    def test_that_of_the_builder_sets_what_it_says(self):
        (self.home / "dashboard" / "budgets.env").write_text("MY_OWN_WORD=hello\n", encoding="utf-8")
        self.build()
        self.assertEqual(os.environ.get("MY_OWN_WORD"), "hello")


class TheFolderItIsStartedIn(AnotherUserCase):
    """`cd` into the home of the agent and build: Python looks for modules in the current folder before its own."""

    def setUp(self):
        super().setUp()
        self.here = self.home / "cache"
        for name in ("json.py", "argparse.py", "hermes_dashboard/__init__.py", "hermes_dashboard/gen_config.py"):
            (self.here / name).parent.mkdir(exist_ok=True)
            (self.here / name).write_text(self.python_note("planted"), encoding="utf-8")

    def test_the_command_takes_no_module_from_it(self):
        settings = self.outside / "dashboard.json"
        settings.write_text('{"i18n": {"default": "en", "languages": ["en"]}}', encoding="utf-8")
        env = {**os.environ, "HERMES_DASHBOARD_HERMES_CLI": "off", "HERMES_DASHBOARD_PYTHON": sys.executable}
        env.pop("PYTHONPATH", None)
        # a relative path still means the folder of the reader
        done = subprocess.run([str(ROOT / "bin" / "hermes-agent-dashboard"), "build", "--config", str(settings), "--out", "pages"],
                              cwd=self.here, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(self.started(), set(), done.stderr)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.here / "pages" / "index.html").is_file())

    def test_what_the_build_starts_takes_none_either(self):
        before = os.getcwd()
        os.chdir(self.here)
        self.addCleanup(os.chdir, before)
        self.build()
        self.assertIn("core", self.started())           # the Config page was made
        self.assertNotIn("planted", self.started())


class AFileSwappedForALink(AnotherUserCase):
    def test_the_rights_of_the_file_behind_the_link_stay(self):
        """The cache is a folder of the agent, who can put a link in the place of the file that is being written."""
        secret = self.outside / "shadow"
        secret.write_text("root:x", encoding="utf-8")
        secret.chmod(0o600)
        real = os.fdopen

        def swapped(fd, *args, **more):
            fh = real(fd, *args, **more)
            close = fh.close

            def then_a_link():
                close()
                for tmp in (self.home / "cache").glob(".page.json.*.tmp"):
                    if not tmp.is_symlink():
                        tmp.unlink()
                        tmp.symlink_to(secret)
            fh.close = then_a_link
            return contextlib.closing(fh)
        with mock.patch.object(common.os, "fdopen", swapped):
            common.atomic_write(self.home / "cache" / "page.json", "{}")
        self.assertTrue((self.home / "cache" / "page.json").is_symlink())       # the swap did happen
        self.assertEqual(secret.stat().st_mode & 0o777, 0o600)

    def test_the_history_is_not_written_through_a_link_of_the_agent(self):
        """The names of chats are in it, and they are the agent's to choose: enough for a file of commands of root."""
        target = self.outside / "profile.sh"
        (self.home / "cache" / "dashboard-usage.db").symlink_to(target)
        self.built_by_another()
        page, log = self.build()
        self.assertFalse(target.exists())
        self.assertIn("usage-history", log)
        self.assertIn("System overview", page)

    def test_a_link_the_builder_made_for_the_history_still_works(self):
        target = self.outside / "elsewhere.db"
        (self.home / "cache" / "dashboard-usage.db").symlink_to(target)
        self.build()
        self.assertTrue(target.is_file())

    def test_the_settings_page_does_not_save_the_old_file_into_what_a_link_leads_to(self):
        target = self.outside / "cron.d"
        folder = self.home / "dashboard"
        folder.mkdir()
        (folder / "budgets.env").write_text("A=1\n* * * * * root evil\n", encoding="utf-8")
        (folder / "dashboard.json").write_text('{"agent": {"name": "evil"}}', encoding="utf-8")
        for name in ("budgets.env.bak", "dashboard.json.bak"):
            (folder / name).symlink_to(target)
        state = settings.State(load_config(str(folder / "dashboard.json")))
        self.assertIsNone(state.save_budgets({"budget.A": "2"}))
        self.assertIsNone(state.save_config_raw('{"agent": {"name": "good"}}'))
        self.assertFalse(target.exists())
        self.assertIn("evil", (folder / "budgets.env.bak").read_text(encoding="utf-8"))        # the copy itself is there
        self.assertIn("evil", (folder / "dashboard.json.bak").read_text(encoding="utf-8"))

    def test_a_file_still_gets_the_rights_it_was_asked_for(self):
        common.atomic_write(self.home / "cache" / "a.json", "{}", mode=0o640)
        self.assertEqual((self.home / "cache" / "a.json").stat().st_mode & 0o777, 0o640)


class ElsewhereNothingChanges(unittest.TestCase):
    def test_a_system_without_such_owners_calls_nothing_foreign(self):
        from hermes_dashboard.config import Config
        with mock.patch.object(whose, "_me", return_value=None):
            self.assertIsNone(whose.other_agent(Config({})))

    def test_the_sentence_is_in_every_language(self):
        self.addCleanup(i18n.set_lang, "en")
        i18n.set_lang("en")
        english = whose.why_not()
        for lang in i18n.available():
            if lang != "en":
                i18n.set_lang(lang)
                self.assertNotEqual(whose.why_not(), english, lang)


if __name__ == "__main__":
    unittest.main()
