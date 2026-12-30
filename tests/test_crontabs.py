"""The build and other jobs of the machine may be scheduled in /etc/cron.d or /etc/crontab, not in the crontab of a user.

There a name of a user stands before the command. The files are written the way Debian and an owner write them.
"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_honest_numbers import HomeCase  # noqa: E402

from hermes_dashboard import build, gen_cron, sysinfo  # noqa: E402

BUILD = "/opt/hermes-agent-dashboard/bin/hermes-agent-dashboard build --config /srv/hermes/dashboard.json"


class CrontabCase(HomeCase):
    def setUp(self):
        super().setUp()
        self.etc = self.home / "etc"
        (self.etc / "cron.d").mkdir(parents=True)
        self.own = ""
        for name, value in (("SYSTEM_CRONTAB", self.etc / "crontab"), ("CRON_D", self.etc / "cron.d"),
                            ("_run", lambda cmd, timeout=10: self.own if cmd == ["crontab", "-l"] else "")):
            patch = mock.patch.object(sysinfo, name, value, create=True)
            patch.start()
            self.addCleanup(patch.stop)

    def system(self, name: str, said: str):
        (self.etc / name).write_bytes(said.encode("utf-8"))

    def every(self) -> int | None:
        return sysinfo.cron_every_minutes("hermes-agent-dashboard")


class TheBuildInTheFilesOfTheSystem(CrontabCase):
    def test_the_page_knows_its_rhythm(self):
        """Without it the page says "on schedule" and calls itself old only after a day."""
        self.use({"i18n": {"languages": ["en"]}, "views": {"config_map": False}})
        self.system("cron.d/dashboard", f"SHELL=/bin/bash\nPATH=/usr/local/bin:/usr/bin\n# the pages\n\n*/10 * * * *\troot\t{BUILD}\n")
        with contextlib.redirect_stderr(io.StringIO()):
            build.build_all(self.cfg, out_dir=self.home / "out")
        for name in ("index.html", "connectors.html"):
            self.assertIn("every = 10,", (self.home / "out" / name).read_text(encoding="utf-8"), name)
        self.assertIn("every 10 min", (self.home / "out" / "index.html").read_text(encoding="utf-8"))

    def test_another_job_that_mentions_the_folder(self):
        """It stands first, and the page would call itself old by the rhythm of that job."""
        self.use({"i18n": {"languages": ["en"]}, "views": {"connectors": False, "config_map": False}})
        self.own = f"0 * * * * cd /srv/hermes-agent-dashboard && git pull -q\n*/10 * * * * {BUILD}\n"
        with contextlib.redirect_stderr(io.StringIO()):
            build.build_all(self.cfg, out_dir=self.home / "out")
        self.assertIn("every = 10,", (self.home / "out" / "index.html").read_text(encoding="utf-8"))

    def test_a_build_that_rests_does_not_take_the_rhythm_of_another_job(self):
        self.use({"i18n": {"languages": ["en"]}, "views": {"connectors": False, "config_map": False}})
        for when in ("*/30 * * * 1-5", "*/30 8-20 * * *"):
            self.own = f"0 * * * * cd /srv/hermes-agent-dashboard && git pull -q\n{when} {BUILD}\n*/5 * * * * savelog /var/log/hermes-dashboard.log\n"
            with contextlib.redirect_stderr(io.StringIO()):
                build.build_all(self.cfg, out_dir=self.home / "out")
            self.assertIn("every = 0,", (self.home / "out" / "index.html").read_text(encoding="utf-8"), when)

    def test_the_crontab_of_the_system(self):
        self.system("crontab", f"17 *\t* * *\troot\tcd / && run-parts --report /etc/cron.hourly\n*/15 * * * * hermes {BUILD}\n")
        self.assertEqual(self.every(), 15)

    def test_a_file_cron_itself_passes_over(self):
        for name in ("dashboard.dpkg-old", "dashboard.bak", ".dashboard", "dashboard~"):
            self.system(f"cron.d/{name}", f"*/5 * * * * root {BUILD}\n")
        self.assertIsNone(self.every())

    def test_files_nobody_can_read(self):
        self.system("cron.d/a-odd", "\xff\xfe */5 * * * *")
        (self.etc / "cron.d" / "b-folder").mkdir()
        self.system("cron.d/c-short", "*/5 * * * * root\n*/5 * *\n@reboot root " + BUILD + "\n")
        self.assertIsNone(self.every())
        self.system("cron.d/d-good", f"*/20 * * * * root {BUILD}")          # without a line end, as an editor may leave it
        self.assertEqual(self.every(), 20)

    def test_the_user_is_no_part_of_the_command(self):
        self.system("cron.d/x", "*/5 * * * * hermes-agent-dashboard /usr/bin/true\n")
        self.assertIsNone(self.every())

    def test_inside_hermes_they_are_not_read(self):
        self.system("cron.d/dashboard", f"*/10 * * * * root {BUILD}\n")
        self.cfg.data = self.home
        self.assertEqual(sysinfo.crontab_lines(), [])


class HowOften(CrontabCase):
    def test_other_ways_to_say_it(self):
        for when, minutes in (("*/30 * * * *", 30), ("0,30 * * * *", 30), ("7-59/20 * * * *", 20), ("5-59/15 * * * *", 15), ("12 * * * *", 60),
                              ("@hourly", 60), ("* * * * *", 1), ("0,10,40 * * * *", 30), ("*/45 * * * *", 45)):
            self.own = f"MAILTO=me@example.org\n{when} {BUILD}\n"
            self.assertEqual(self.every(), minutes, when)

    def test_a_job_that_rests_has_no_such_rhythm(self):
        """The page of a build for working days must not call itself out of date every Saturday."""
        for when in ("*/30 * * * 1-5", "*/30 8-20 * * *", "*/30 * 1 * *", "0 3 * * *", "@daily", "@reboot", "*/0 * * * *", "a/5 * * * *", "5/15 * * * *", "0-90/10 * * * *", "0,70-59 * * * *", "0,50-10 * * * *"):
            self.own = f"{when} {BUILD}\n"
            self.assertIsNone(self.every(), when)


class TheTimeline(CrontabCase):
    def test_jobs_of_the_system_are_drawn_as_well(self):
        self.use({"cron": {"system_jobs": [{"match": "backup.sh", "label": "Backup"}, {"match": "sync.sh", "label": "Sync"}, {"match": "own.sh", "label": "Own"}]}})
        self.own = "5 6 * * * /opt/own.sh\n"
        self.system("cron.d/backup", "MAILTO=root\n30 4 * * * root /opt/backup.sh --all\n*/15 * * * * root /opt/sync.sh\n")
        plotted, background = gen_cron.load_system_jobs()
        self.assertEqual({(j["name"], j["hour"], j["min"]) for j in plotted}, {("Backup", 4, 30), ("Own", 6, 5)})
        self.assertEqual(background, ["sync every 15 min"])

    def test_the_time_of_the_sync(self):
        self.system("cron.d/sync", "10 4 * * * root /opt/git-autosync.sh\n")
        self.assertEqual(sysinfo.cron_hhmm("autosync"), "04:10")


if __name__ == "__main__":
    unittest.main()
