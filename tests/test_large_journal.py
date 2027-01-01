"""A large state.db: a build must not read all the messages of a year for every number, nor again because the agent is at work.

The text of a message stands before its time and its tool, and SQLite walks through all of it to reach them. usage_history keeps these few
fields beside the history; the numbers have to be the ones state.db gives.
"""
from __future__ import annotations

import contextlib
import io
import itertools
import re
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_honest_numbers import DAY, HomeCase  # noqa: E402

from hermes_dashboard import build, common, gen_connectors, gen_memory_work, gen_tool_failures, gen_usage, gen_year, usage_history  # noqa: E402

FAT = "lorem ipsum " * 40_000


class JournalCase(HomeCase):
    def setUp(self):
        super().setUp()
        self.sql("DROP TABLE messages", "CREATE TABLE messages(id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, tool_call_id TEXT, "
                 "tool_calls TEXT, tool_name TEXT, timestamp REAL, finish_reason TEXT, reasoning TEXT, display_kind TEXT)",
                 "CREATE INDEX idx_messages_session ON messages(session_id, timestamp)")
        self.session("old", ago=90 * DAY)
        self.session("new", ago=DAY)
        self.message("old", 90, "tool", "terminal", FAT)
        self.message("old", 89, "assistant", content=FAT, finish_reason="stop")
        self.message("new", 1, "user", content="hello")
        self.message("new", 1, "tool", "memory", '{"ok": true}')
        self.message("new", 1, "assistant", finish_reason="stop")

    def message(self, sid, days, role, tool=None, content="", **kw):
        self.insert("messages", session_id=sid, role=role, tool_name=tool, content=content, timestamp=self.now - days * DAY, **kw)

    def record(self) -> str:
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            usage_history.record()
        return said.getvalue()

    def numbers(self) -> dict:
        """Everything the page takes from the messages."""
        self.cfg.memo = {}
        with contextlib.closing(common.connect_ro()) as db:
            tools = {days: gen_usage.tool_calls(db, days) for days in (7, 30, 0)}
        used = gen_connectors._used()
        return {"tools": tools, "used": {k: used[k] for k in ("tools", "sources")}, "year": gen_year._counted()[0],
                "memory": gen_memory_work._tool_calls(("memory",), self.now - 30 * DAY), "failures": gen_tool_failures.collect(),
                "night": gen_memory_work._errors("dream", self.now - 30 * DAY), "kpi": build.collect_kpis(self.cfg)["MEMCALLS"]}

    def slow(self) -> dict:
        """The same, from state.db itself."""
        self.cfg.lines = False
        return self.numbers()


class AnAgentAtWork(JournalCase):
    def test_a_question_is_answered_once_in_a_build(self):
        """Every write of the agent changes the stamp. Three languages asked the whole journal 24 times over."""
        self.use({**self.conf, "i18n": {"languages": ["en", "ru", "zh"]}, "views": {"config_map": False}})
        writes, asked = itertools.count(), []
        real = gen_connectors._used
        with mock.patch.object(common, "_stamp", lambda: next(writes)), mock.patch.object(build, "run_collectors"), \
                mock.patch.object(gen_connectors, "_used", lambda: asked.append(1) or real()), contextlib.redirect_stderr(io.StringIO()):
            build.build_all(self.cfg, out_dir=self.home / "out")
        self.assertEqual(len(asked), 1)
        for name in ("connectors.html", "connectors.ru.html", "connectors.zh.html"):
            page = (self.home / "out" / name).read_text(encoding="utf-8")
            self.assertRegex(page, r'data-count="ok">[1-9]', name)

    def test_and_the_next_build_asks_anew(self):
        self.use({**self.conf, "i18n": {"languages": ["en"]}, "views": {"connectors": False, "config_map": False}})

        def messages() -> str:          # of the whole year: a day may end between two builds
            with mock.patch.object(build, "run_collectors"), contextlib.redirect_stderr(io.StringIO()):
                build.build_all(self.cfg, out_dir=self.home / "out")
            return re.search(r'id="year".*?<div class="uml">Requests</div><div class="umv">(\d+)', (self.home / "out" / "index.html").read_text(encoding="utf-8"), re.S)[1]
        before = int(messages())
        self.message("new", 0, "assistant", finish_reason="stop")
        self.assertEqual(int(messages()), before + 1)

    def test_outside_a_build_the_agent_is_followed(self):
        """The settings page lives for months."""
        writes = itertools.count()
        with mock.patch.object(common, "_stamp", lambda: next(writes)):
            self.assertNotEqual(common.recall(("x",), lambda: next(writes)), common.recall(("x",), lambda: next(writes)))


class OldTextIsReadOnce(JournalCase):
    def spoil(self):
        """Breaks the chain of pages the text of the old message lies in: whoever walks through it gets an error."""
        path = self.home / "state.db"
        raw = bytearray(path.read_bytes())
        size = int.from_bytes(raw[16:18], "big")
        pages = [p for p in range(size, len(raw), size) if raw[p + 4:p + 200].count(b"lorem ipsum") > 10]
        self.assertGreater(len(pages), 2 * len(FAT) // size - 4, "the texts of both old messages")
        for at in pages:
            raw[at:at + 4] = b"\x7f\xff\xff\xff"
        path.write_bytes(raw)

    def test_the_second_build_does_not_touch_it(self):
        self.record()
        before = self.numbers()
        self.spoil()
        for n in (1, 2):
            with contextlib.closing(sqlite3.connect(self.home / "state.db")) as db, self.assertRaises(sqlite3.DatabaseError):
                db.execute("SELECT timestamp FROM messages WHERE id = ?", (n,)).fetchone()
        self.assertEqual(self.record(), "")
        self.assertEqual(self.numbers(), before)


class TheNumbersAreThoseOfTheJournal(JournalCase):
    def same(self, why: str) -> dict:
        self.assertEqual(self.record(), "", why)
        self.assertTrue(self.cfg.lines, why)
        fast = self.numbers()
        self.assertEqual(fast, self.slow(), why)
        return fast

    def test_whatever_happens_to_the_messages(self):
        for n in range(6):
            self.message("new", n + 1, "tool", "web_search", '{"error": "timeout"}', tool_call_id="call_%020d" % n)
        self.session("cron_dream_1", "cron", ago=2 * DAY)
        self.message("cron_dream_1", 2, "user", content='{"dream_error": "x"}')
        self.message("new", 1, "assistant", display_kind="hidden", finish_reason="stop")
        first = self.same("the first copy")
        self.assertEqual([round((self.now - at) / DAY) for at in first["night"]], [2])
        self.assertEqual((first["tools"][0]["terminal"], first["tools"][30]["web_search"], first["failures"][0]["count"]), (1, 6, 6))

        self.message("new", 0, "assistant")
        now = self.same("an answer that is not finished")
        self.sql("UPDATE messages SET finish_reason = 'stop' WHERE id = (SELECT max(id) FROM messages)")
        self.assertEqual(sum(self.same("and then is")["year"].values()), sum(now["year"].values()) + 1)

        self.sql("DELETE FROM messages WHERE tool_name = 'web_search'")
        self.assertNotIn("web_search", self.same("a chat that was wound back")["tools"][0])

        self.sql("DELETE FROM messages", "DELETE FROM sqlite_sequence")
        self.message("old", 60, "tool", "read_file")
        tools = self.same("a state.db from a backup: old numbers, other messages")["tools"][0]
        self.assertEqual((tools["read_file"], tools.get("terminal")), (1, None), "a chat that is there is read from state.db alone")

    def test_a_copy_that_cannot_be_made(self):
        """Then the page is slow and right."""
        right = self.slow()
        with mock.patch.object(usage_history, "LINES", ("CREATE TABLE no such",)):
            said = self.record()
        self.assertIn("without the shortcut", said)
        self.assertFalse(self.cfg.lines)
        self.assertEqual(self.numbers(), right)
        self.assertEqual(self.record(), "")
        with mock.patch.object(usage_history, "LINES", ("CREATE TABLE no such",)):       # an older copy is there now, and it is behind
            self.message("new", 0, "tool", "memory")
            self.record()
        self.assertEqual(self.numbers()["tools"][7]["memory"], 2)

    def copied(self) -> int:
        with contextlib.closing(sqlite3.connect(self.cfg.cache / usage_history.FILE)) as db:
            return db.execute("SELECT count(*) FROM kept_lines").fetchone()[0]

    def test_a_copy_that_fails_half_way_is_left_as_it_was(self):
        self.record()
        before = self.copied()
        self.sql("DELETE FROM messages WHERE session_id = 'old'")
        with mock.patch.object(usage_history, "_answer", return_value="no_such_column"):        # after the rows of the deleted ones have gone
            self.assertIn("without the shortcut", self.record())
        self.assertEqual(self.copied(), before)
        self.assertFalse(self.cfg.lines)

    def test_a_history_that_could_not_be_written(self):
        """The copy was made and then given up with everything else: nobody may be sent to it."""
        right = self.slow()
        with mock.patch.object(usage_history, "_copy", side_effect=sqlite3.OperationalError("disk full")), self.assertRaises(sqlite3.OperationalError):
            self.record()
        self.assertFalse(self.cfg.lines)
        self.assertEqual(self.numbers(), right)

    def test_a_history_that_is_gone_or_damaged_after_it_was_written(self):
        right = self.same("before")
        for spoil in (Path.unlink, lambda p: p.write_bytes(b"no database" * 500)):
            self.record()
            self.assertTrue(self.cfg.lines)
            spoil(self.cfg.cache / usage_history.FILE)
            common.connect_ro().close()
            self.assertFalse(self.cfg.lines)
            self.assertEqual(self.numbers(), right)

    def test_a_journal_of_an_old_hermes(self):
        self.sql("ALTER TABLE messages RENAME TO m", "CREATE TABLE messages(session_id TEXT, tool_name TEXT, timestamp REAL)",
                 "INSERT INTO messages SELECT session_id, tool_name, timestamp FROM m")
        self.assertEqual(self.record(), "")
        self.assertFalse(self.cfg.lines)

    def test_the_copy_has_no_word_of_the_text(self):
        self.message("new", 0, "user", content="aunt-petunia", tool_calls="aunt-petunia", reasoning="aunt-petunia")
        self.assertEqual(self.record(), "")
        with contextlib.closing(sqlite3.connect(self.cfg.cache / usage_history.FILE)) as db:
            self.assertEqual(db.execute("SELECT session_id, role FROM kept_lines ORDER BY id DESC LIMIT 1").fetchone(), ("new", "user"))
        self.assertNotIn(b"aunt-petunia", (self.cfg.cache / usage_history.FILE).read_bytes())


if __name__ == "__main__":
    unittest.main()
