"""The Config view inside Hermes (gen_settings_file.py): what the owner has set in config.yaml, and nothing that opens a door.

What a person who opens the tab needs: to see first what was changed on this agent, and what Hermes would do without the change; to
find the rest of it by subject; to be told what is not there and why; and to be able to show the page to somebody else without giving away a key, an address with a key in it, who writes to
the agent, or what the owner wrote about themselves in a prompt. The build may start nothing and import nothing for it.
"""
from __future__ import annotations

import contextlib
import html as markup
import io
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from hermes_dashboard import build, embedded, gen_connectors, gen_settings_file, i18n, setting_notes  # noqa: E402
from hermes_dashboard.i18n import set_lang  # noqa: E402
from test_plugin_mode import Case  # noqa: E402


# Put together from pieces: the repository has a test of its own against ids and folders that look like those of a real installation
CHAT, PERSON, OTHER, HOME_OF = int("-100" + "12345" * 2), 987654 * 1000 + 321, 123456 * 1000 + 789, "/home/" + "petrova/"

# Made up, in the shapes the real ones have. Each may stand only in the file.
SECRETS = {
    "an API key under its name": {"custom_providers": [{"name": "mine", "api_key": "abc123shortkey"}]},
    "a key under a name nobody has thought of": {"terminal": {"greeting": "sk-proj-A1b2C3d4E5f6G7h8I9j0"}},
    "a long random word": {"browser": {"profile": "9f86d081884c7d659a2feaa0c55ad015"}},
    "a random word in the middle of an ordinary one": {"browser": {"engine": "chrome:Zx81kQp7Lm2Vt9"}},
    "a numeric password": {"terminal": {"sudo_password": 73915482}},
    "a password inside an address": {"browser": {"cdp_url": "wss://anna:hunter2pass@cdp.example.com:9222/devtools"}},
    "a key in the path of an address": {"web": {"extract_backend": "https://api.example.com/v1/tenantzebra/run"}},
    "a key in the query of an address": {"model": {"base_url": "https://llm.example.com/v1?k=querysecret"}},
    "a key as the name of a host": {"model": {"base_url": "https://eo9k2m4x7q1z8w3v.m.example.net/v1"}},
    "an address without its scheme": {"network": {"proxy": "anna:hunter2pass@proxy.example.com"}},
    "the environment of a server": {"mcp_servers": {"notes": {"env": {"NOTES_HANDLE": "plainword"}}}},
    "the arguments of a server": {"mcp_servers": {"notes": {"command": "npx", "args": ["--access", "plainword"]}}},
    "the headers of a server": {"mcp_servers": {"notes": {"headers": {"X-Any": "plainword"}}}},
    "a plugin keeps it in a word of its own": {"plugins": {"entries": {"radio": {"config": {"station": "plainword"}}}}},
    "a section this page does not know": {"my_own_section": {"note": "plainword"}},
    "the id of a chat": {"cron": {"deliver_to": CHAT}},
    "the id of a chat inside a word": {"cron": {"deliver": f"telegram:{PERSON}:2340"}},
    "the id of a person as the name of a setting": {"telegram": {"channel_prompts": {str(PERSON): "be brief"}}},
    "the ids of people in a list": {"telegram": {"allowed_chats": [PERSON, OTHER]}},
    "the short id of a topic": {"slack": {"home_channel_id": 23405}},
    "a phone number": {"stt": {"language": "+66 81 234 5678"}},
    "a mail address": {"display": {"skin": "anna.petrova@example.com"}},
    "the name of the owner": {"agent": {"owner_name": "Petrova"}},
    "what the owner wrote in a prompt": {"agent": {"system_prompt": "Anna Petrova has two children"}},
    "a text over several lines": {"display": {"tagline": "first line\nsecond line of Petrova"}},
    "a name in another alphabet": {"agent": {"personality": "Мама Аня"}},
    "a name in another alphabet as a setting": {"display": {"platforms": {"Мама Аня": {"tool_progress": "all"}}}},
    "a personality": {"personalities": {"nurse": "You look after Petrova"}},
    "the folder of a person": {"terminal": {"cwd": HOME_OF + "work/journal"}},
    "the folder of a person on Windows": {"terminal": {"cwd": "C:\\Users\\petrova\\work\\journal"}},
    "the home folder itself": {"terminal": {"cwd": HOME_OF.rstrip("/")}},
    "the home folder itself on Windows": {"terminal": {"cwd": "C:\\Users\\petrova"}},
    "a file as an address": {"database": {"url": "sqlite:///" + HOME_OF + "state.db"}},
    "an address of a long scheme": {"database": {"url": "postgresql+psycopg2://db.example.com/tenantzebra"}},
    "a short password in a section of secrets": {"secrets": {"smtp": "hunter2pass"}, "auth": {"basic": "anna:hunter2pass", "telegram_code": 48213}},
    "a key of letters and slashes": {"browser": {"engine": "wJalrXUtnFEMI/KMDENG/bPxRfiCYzEXAMPLEkEY"}},
    "a prompt of one word": {"agent": {"system_prompt": "Petrova"}},
    "a short id in a list of nobody knows what": {"telegram": {"allowed": [54321], "reply_to": 23405}},
    "a short id of a recipient": {"cron": {"deliver_to": 54321}},
    "a person as the name of a map": {"telegram": {"extra": {"petrova_a": {"role": "admin"}}}},
    "a person as the name of a server": {"mcp_servers": {"Anna Petrova": {"enabled": True}}},
    "a password as a number in quotes": {"terminal": {"sudo_password": "73915482"}},
    "a command the owner allowed": {"command_allowlist": ["curl https://x.example.com/plainword"]},
}
NEEDLES = ("abc123shortkey", "A1b2C3d4", "9f86d081", "Zx81kQp7", "73915482", "hunter2pass", "tenantzebra", "querysecret", "eo9k2m4x", "plainword", str(-CHAT), str(PERSON),
           str(OTHER), "23405", "234 5678", "petrova", "Petrova", "children", "second line", "Мама", "be brief", "48213", "54321", "wJalrXU", "MDENG")


class TheRows(unittest.TestCase):
    def setUp(self):
        set_lang("en")

    def shown(self, data: dict) -> dict:
        """{setting: value} as the reader sees them."""
        return {row.name: row.value for row in gen_settings_file.rows(data)}

    def test_an_ordinary_setting_is_shown_as_it_is(self):
        got = self.shown({
            "model": {"provider": "openai-codex", "default": "gpt-5.5", "context_length": 272000, "base_url": "https://openrouter.ai/api/v1"},
            "fallback_providers": [{"provider": "anthropic", "model": "claude-haiku-4-5-20251001"}, {"provider": "openrouter", "model": "deepseek/deepseek-v4:free"}],
            "timezone": "Asia/Bangkok", "compression": {"enabled": True, "threshold": 0.5}, "tool_output": {"max_bytes": 52428800},
            "agent": {"max_tokens": 4096}, "display": {"language": "ru", "show_cost": False, "quiet_hours": "23:00-07:30"},
            "curator": {"schedule": "0 3 * * 1-5"}, "toolsets": ["hermes-cli", "web"], "webapp": {"host": "127.0.0.1:9119"}, "memory": {"provider": "holographic"},
            "plugins": {"enabled": ["disk-cleanup", "hermes-agent-dashboard"]}, "telegram": {"require_mention": True}, "platforms": {"telegram": {"mode": "polling", "extra": {"poll_interval": 300}}},
            "voice": {"record_key": "ctrl+b"}, "tts": {"elevenlabs": {"model_id": "eleven_multilingual_v2"}, "threads": {"max_threads": 4}},
            "custom_providers": [{"name": "local-llm", "key_env": "MY_PROVIDER_KEY"}], "delegation": {"max_tokens": "4096"},
            "mcp_servers": {"linear": {"auth": "oauth"}}, "session_reset": {"mode": "both"}, "smart_model_routing": {"cheap_model": "gpt-5.5-mini"}})
        for path, value in {
            "model.provider": "openai-codex", "model.default": "gpt-5.5", "model.context_length": "272000", "model.base_url": "https://openrouter.ai/…",
            "fallback_providers.1.model": "claude-haiku-4-5-20251001", "fallback_providers.2.model": "deepseek/deepseek-v4:free",
            "timezone": "Asia/Bangkok", "compression.enabled": "yes", "compression.threshold": "0.5", "tool_output.max_bytes": "52428800", "agent.max_tokens": "4096",
            "display.language": "ru", "display.show_cost": "no", "display.quiet_hours": "23:00-07:30", "curator.schedule": "0 3 * * 1-5", "toolsets": "hermes-cli, web",
            "webapp.host": "127.0.0.1:9119", "memory.provider": "holographic", "plugins.enabled": "disk-cleanup, hermes-agent-dashboard",
            "telegram.require_mention": "yes", "platforms.telegram.mode": "polling", "platforms.telegram.extra.poll_interval": "300",
            "voice.record_key": "ctrl+b", "tts.elevenlabs.model_id": "eleven_multilingual_v2", "custom_providers.1.name": "local-llm",
            "custom_providers.1.key_env": "MY_PROVIDER_KEY", "delegation.max_tokens": "4096", "mcp_servers.linear.auth": "oauth",
            "session_reset.mode": "both", "smart_model_routing.cheap_model": "gpt-5.5-mini",
        }.items():
            self.assertEqual(got.get(path), value, path)

    def test_what_opens_a_door_or_names_a_person_is_not_shown(self):
        for what, data in SECRETS.items():
            with self.subTest(what):
                found = gen_settings_file.rows(data)
                self.assertTrue(found, "that the setting is there is said")
                for needle in NEEDLES:
                    self.assertNotIn(needle, repr(found))

    def test_the_name_of_a_variable_is_not_its_value(self):
        got = self.shown({"custom_providers": [{"api_key": "${MY_PROVIDER_KEY}"}], "model": {"api_key": "${KEY:-abc123shortkey}"}})
        self.assertEqual(got["custom_providers.1.api_key"], "${MY_PROVIDER_KEY}")
        self.assertNotIn("abc123", got["model.api_key"])

    def test_how_much_there_is_can_be_said_without_saying_what(self):
        got = self.shown({"telegram": {"allowed_chats": [PERSON, OTHER]}, "agent": {"system_prompt": "Be brief, please"}, "hooks": {}, "display": {"skin": ""}})
        self.assertEqual(got["telegram.allowed_chats"], "2 entries")
        self.assertEqual(got["agent.system_prompt"], "text, 16 characters")
        self.assertEqual((got["hooks"], got["display.skin"]), ("empty", "empty"))

    def test_a_file_that_makes_no_sense_ends(self):
        """YAML can refer to itself, name a setting with a number and hold thousands of lines."""
        loop = {"enabled": True}
        loop["again"] = loop
        found = gen_settings_file.rows({"display": loop, 7: {None: 1}, "x": None, "model": "gpt-5.5", "skills": {f"s{n}": True for n in range(5000)}})
        self.assertLessEqual(len(found), gen_settings_file.MOST + 1)
        self.assertEqual({row.name: row.value for row in found}["model"], "gpt-5.5")
        self.assertEqual(gen_settings_file.rows(["not", "a", "mapping"]), [])


# What Hermes does by itself, in the shapes of hermes_cli/config_defaults.py
DEFAULTS = {
    "model": "", "timezone": "", "fallback_providers": [], "toolsets": ["hermes-cli"],
    "agent": {"max_turns": None, "clarify_timeout": 90}, "compression": {"enabled": True, "threshold": 0.5},
    "auxiliary": {task: {"provider": "auto", "model": "", "timeout": 120} for task in ("vision", "compression", "title_generation", "approval")},
    "display": {"language": "en", "show_reasoning": True, "user_message_preview": {"first_lines": 2, "last_lines": 2}},
    "tts": {"elevenlabs": {"voice_id": "pNInz6obpgDQGcFmaJgB"}}, "voice": {"voice_chat_mode": "auto"},
    "telegram": {"allowed_chats": "", "require_mention": True}, "discord": {"voice_fx": {"enabled": False}},
    "terminal": {"sudo_password": ""}, "cron": {}, "slack": {}, "plugins": {"auto_apply": True},
}


class WhatWasChanged(unittest.TestCase):
    """The owner opens the tab to see what is different on this agent, not the hundreds of lines Hermes has written down itself."""

    def setUp(self):
        set_lang("en")

    def rows(self, data: dict, defaults=DEFAULTS) -> dict:
        return {row.name: row for row in gen_settings_file.rows(data, defaults)}

    def test_a_setting_is_changed_added_or_as_in_hermes(self):
        got = self.rows({"compression": {"enabled": True, "threshold": 0.28}, "agent": {"max_turns": 35, "clarify_timeout": 90, "tone": "calm"},
                         "timezone": "Asia/Bangkok", "mcp_servers": {"notes": {"enabled": True}}, "plugins": {"auto_apply": False, "enabled": ["radio"]}})
        self.assertEqual({name: row.state for name, row in got.items()}, {
            "compression.enabled": "same", "compression.threshold": "changed", "agent.max_turns": "changed", "agent.clarify_timeout": "same",
            "agent.tone": "added", "timezone": "changed", "mcp_servers.notes.enabled": "added", "plugins.auto_apply": "changed", "plugins.enabled": "added"})
        self.assertEqual({name: row.default for name, row in got.items() if row.state == "changed"},
                         {"compression.threshold": "0.5", "agent.max_turns": "nothing set", "timezone": "nothing set", "plugins.auto_apply": "yes"})

    def test_the_main_model_and_the_reserves_are_a_change(self):
        """Hermes has one empty text for the model and an empty list for the reserves; the file has maps in both places."""
        got = self.rows({"model": {"default": "gpt-5.5", "provider": "openai-codex"},
                         "fallback_providers": [{"provider": "anthropic", "model": "claude-sonnet-5"}]})
        self.assertEqual({row.state for row in got.values()}, {"changed"}, got)
        self.assertEqual({row.default for row in got.values()}, {"nothing set"})

    def test_the_same_thing_written_in_another_way_is_no_change(self):
        got = self.rows({"agent": {"clarify_timeout": "90", "max_turns": ""}, "compression": {"threshold": 0.50}, "fallback_providers": None})
        self.assertEqual({row.state for row in got.values()}, {"same"}, got)

    def test_yes_is_not_one(self):
        self.assertEqual(self.rows({"display": {"show_reasoning": 1}})["display.show_reasoning"].state, "changed")

    def test_without_the_defaults_nothing_is_called_changed(self):
        for unknown in (None, [], "", {}):
            got = self.rows({"compression": {"threshold": 0.28}, "agent": {"max_turns": 35}}, unknown)
            self.assertEqual({(row.state, row.default) for row in got.values()}, {("", "")}, unknown)

    def test_what_hermes_ships_is_no_secret(self):
        """A value that is the same in every Hermes says nothing about the owner. Neither does the name of a section it has itself."""
        got = self.rows({"tts": {"elevenlabs": {"voice_id": "pNInz6obpgDQGcFmaJgB"}}, "display": {"user_message_preview": {"first_lines": 4, "last_lines": 2}},
                         "voice": {"voice_chat_mode": "realtime"}, "discord": {"voice_fx": {"enabled": True}}, "platform_toolsets": {"telegram": ["web", "terminal"]}})
        self.assertEqual({name: row.value for name, row in got.items()}, {
            "tts.elevenlabs.voice_id": "pNInz6obpgDQGcFmaJgB", "display.user_message_preview.first_lines": "4", "display.user_message_preview.last_lines": "2",
            "voice.voice_chat_mode": "realtime", "discord.voice_fx.enabled": "yes", "platform_toolsets.telegram": "web, terminal"})

    def test_a_voice_of_the_owner_is_still_hidden(self):
        row = self.rows({"tts": {"elevenlabs": {"voice_id": "Zx81kQp7Lm2Vt9Rw4Bn6"}}})["tts.elevenlabs.voice_id"]
        self.assertTrue(row.left_out)
        self.assertNotIn("Zx81", repr(row))
        self.assertEqual(row.state, "changed", "that it is the owner's own is said")

    def test_the_defaults_open_no_door(self):
        """The same secrets, and a Hermes that has a default in the very places where they stand."""
        def emptied(value):
            return {k: emptied(v) for k, v in value.items()} if isinstance(value, dict) else [] if isinstance(value, list) else ""
        for what, data in SECRETS.items():
            for defaults in (DEFAULTS, {section: {"enabled": True} for section in data}, {k: v if not isinstance(v, dict) else {} for k, v in emptied(data).items()}):
                with self.subTest(what):
                    found = gen_settings_file.rows(data, defaults)
                    self.assertTrue(found)
                    for needle in NEEDLES:
                        self.assertNotIn(needle, repr(found))

    def test_people_added_to_a_section_of_hermes_are_not_named(self):
        got = self.rows({"display": {"user_message_preview": {"first_lines": 2, "petrova_a": 3, "Petrova": {"lines": 4}}}})
        self.assertNotIn("etrova", repr(got))


class TheView(Case):
    def view(self, text: str | None, lang: str = "", defaults=None) -> str:
        """The view as the build makes it. JSON is YAML too, so any reader of the one will do for the test."""
        if text is not None:
            (self.home / "config.yaml").write_text(text, encoding="utf-8")
        given = ["--defaults"] if defaults is not None else []
        with mock.patch.object(gen_settings_file, "read_yaml", json.loads), \
                mock.patch("sys.stdin", io.StringIO(defaults if isinstance(defaults, str) else json.dumps(defaults))):
            html = self.build(*given)[f"index.{lang}.html" if lang else "index.html"]
        return re.search(r'<section class="view" id="v-cfg">.*?</section>', html, re.S).group(0)

    def test_it_is_there_in_every_language(self):
        words = {"": "Model and reserves", "ru": "Модель и резервы", "zh": "模型与备用"}
        for lang, title in words.items():
            view = self.view(json.dumps({"model": {"default": "gpt-5.5"}}), lang)
            self.assertIn(title, view)
            self.assertIn("gpt-5.5", view)

    CHANGED = {"model": {"default": "gpt-5.5"}, "compression": {"enabled": True, "threshold": 0.28}, "agent": {"tone": "calm"}}

    def buttons(self, view: str) -> dict:
        """{state: (how many it says, whether it is the chosen one)}"""
        return {state: (int(n), on == "true") for state, on, n in
                re.findall(r'<button[^>]*data-show="(\w+)"[^>]*aria-pressed="(\w+)"[^>]*>[^<]*<b>(\d+)</b>', view)}

    def test_it_opens_on_what_was_changed(self):
        view = self.view(json.dumps(self.CHANGED), defaults=DEFAULTS)
        self.assertEqual(self.buttons(view), {"changed": (2, True), "added": (1, False), "all": (4, False)})
        self.assertRegex(view, r'<div id="cfall" data-show="changed"')
        row = re.search(r'<tr class="cfrow" data-s="changed"><td>(?:(?!</tr>).)*threshold.*?</tr>', view).group(0)
        self.assertEqual(re.findall(r"<bdi>([^<]*)</bdi>", row), ["0.28", "0.5"], "the value, and beside it what Hermes does by itself")

    def test_with_nothing_changed_it_opens_on_what_there_is(self):
        self.assertEqual(self.buttons(self.view('{"compression": {"enabled": true}, "agent": {"tone": "calm"}}', defaults=DEFAULTS))["added"], (1, True))
        self.assertEqual(self.buttons(self.view('{"compression": {"enabled": true}}', defaults=DEFAULTS))["all"], (1, True))

    def test_a_hermes_that_does_not_tell_its_defaults(self):
        """An older or a newer one: the list is shown as it was, and why there is nothing to compare with is said."""
        for unknown in (None, "", "not json", "[]", "null"):
            view = self.view(json.dumps(self.CHANGED), defaults=unknown)
            self.assertIn("did not tell its defaults", view)
            self.assertIn("0.28", view)
            self.assertEqual(self.buttons(view), {})
            self.assertNotIn('data-show="changed"', view)

    def test_the_reserves_are_one_line(self):
        chain = [{"provider": "anthropic", "model": "claude-sonnet-5", "key_env": "MY_KEY_NAME"}, {"provider": "gemini", "model": "gemini-3.5-flash"}]
        view = self.view(json.dumps({"fallback_providers": chain}), defaults=DEFAULTS)
        head = re.search(r'<tr class="cfrow cfhd".*?</tr>', view).group(0)
        self.assertLess(head.index("claude-sonnet-5"), head.index("gemini-3.5-flash"))
        self.assertIn("5 settings", head)
        self.assertEqual(view.count('class="cfrow cfin"'), 5, "nothing of it is lost")
        self.assertIn('aria-expanded="false"', head)

    def test_side_jobs_on_one_model_are_one_line(self):
        jobs = {task: {"provider": "openai-codex", "model": "gpt-5.6-terra", "timeout": 120} for task in ("vision", "compression", "title_generation")}
        jobs["approval"] = {"provider": "anthropic", "model": "claude-haiku-5"}
        view = self.view(json.dumps({"auxiliary": jobs}), defaults=DEFAULTS)
        heads = re.findall(r'<tr class="cfrow cfhd".*?</tr>', view)
        self.assertEqual(len(heads), 1, "a job with a model of its own has a line of its own")
        for word in ("3 side jobs", "gpt-5.6-terra", "openai-codex", "auto"):
            self.assertIn(word, heads[0])
        self.assertNotIn("claude-haiku-5", heads[0])
        self.assertEqual(view.count('class="cfrow cfin"'), 9)

    def test_jobs_left_to_hermes_are_not_put_together(self):
        """They have no model of their own, so there is nothing to say about them at once."""
        view = self.view(json.dumps({"auxiliary": {task: {"provider": "auto", "model": ""} for task in ("vision", "approval")}}), defaults=DEFAULTS)
        self.assertNotIn('class="cfrow cfhd"', view)

    def test_an_address_is_not_turned_around_in_arabic(self):
        view = self.view('{"model": {"base_url": "https://openrouter.ai/api/v1"}}', "ar", DEFAULTS)
        self.assertIn("<bdi>https://openrouter.ai/…</bdi>", view)

    def test_a_section_says_how_much_of_it_was_changed(self):
        view = self.view(json.dumps(self.CHANGED), defaults=DEFAULTS)
        memory = re.search(r"<details[^>]*>(?:(?!</details>).)*Memory and long conversations.*?</details>", view, re.S).group(0)
        self.assertRegex(memory, r'data-n="changed"[^>]*>1 of 2<')
        self.assertRegex(memory, r"<details[^>]* open")

    def test_a_long_page_opens_folded(self):
        """Forty lines are open; what comes after them is a line with a number."""
        many = {"model": {f"option_{n}": n for n in range(60)}, "compression": {"threshold": 0.28}}
        opened = re.findall(r'<details class="cfsec"[^>]*?( open)?>', self.view(json.dumps(many), defaults=DEFAULTS))
        self.assertEqual(opened, [" open", ""])

    def test_on_paper_nothing_is_folded(self):
        """A printed page cannot be clicked: what is folded on the screen would be missing there without a word. The list that was
        chosen and the search stay as they are, the reader has chosen them."""
        css = re.sub(r"/\*.*?\*/", "", (ROOT / "assets" / "embedded.css").read_text(encoding="utf-8"), flags=re.S)
        blocks = re.findall(r"@media ([^{]+)\{((?:[^{}]*\{[^{}]*\})*)\s*\}", css)
        always = re.sub(r"@media [^{]+\{(?:[^{}]*\{[^{}]*\})*\s*\}", "", css)
        paper = always + "".join(rules for media, rules in blocks if "screen" not in media)
        hidden = [one for sels, said in re.findall(r"([^{}]+)\{([^{}]*)\}", paper) if "display:none" in said for one in sels.strip().split(",")]
        self.assertIn(".cfctl", hidden, "the rules are read")
        self.assertIn("#cfall .miss", hidden, "what the search has left out stays out")
        self.assertEqual([one for one in hidden if ".cfin" in one], [], "the settings of a group")
        printed = "".join(rules for media, rules in blocks if media.strip() == "print")
        self.assertRegex(printed, r"\.cfsec::details-content\{[^}]*content-visibility:visible", "a section that is not open")

    def why(self, view: str) -> dict:
        """{the setting: the sentence under its name, "" if there is none}"""
        found = {}
        for row in re.findall(r'<tr class="cfrow.*?</tr>', view, re.S):
            name = markup.unescape(re.sub(r"<[^>]+>", "", re.search(r'<code class="cfk">.*?</code>', row).group(0)))
            said = re.search(r'<span class="cfwhy">(.*?)</span>', row)
            found[name] = markup.unescape(said.group(1)) if said else ""
        return found

    def test_a_setting_says_what_it_does(self):
        """Whoever does not know the documentation by heart reads what compression.threshold is, in the language of Hermes."""
        for lang, word in (("", "compressed"), ("ru", "сжим"), ("ja", "圧縮")):
            self.assertIn(word, self.why(self.view(json.dumps(self.CHANGED), lang, DEFAULTS))["compression.threshold"])

    def test_it_says_so_without_the_defaults_too(self):
        self.assertIn("compressed", self.why(self.view(json.dumps(self.CHANGED)))["compression.threshold"])

    def test_what_hermes_does_not_know_is_not_explained(self):
        """A plugin may call a setting what it likes, and a hidden name must not be given away by a sentence about it."""
        why = self.why(self.view(json.dumps({"agent": {"tone": "calm"}, "plugins": {"entries": {"notes": {"settings": {"threshold": 3}}}},
                                             "mcp_servers": {"notes": {"enabled": True}}, "telegram": {"extra": {"rich_messages": True, str(PERSON): {"enabled": True}}}}), defaults=DEFAULTS))
        self.assertEqual({name for name, said in why.items() if said}, {"telegram.extra.rich_messages"})

    def test_a_chain_of_reserves_is_explained_once(self):
        one = {"provider": "anthropic", "model": "claude-sonnet-5", "key_env": "MY_KEY_NAME"}
        why = self.why(self.view(json.dumps({"fallback_providers": [one, one]}), defaults=DEFAULTS))
        self.assertEqual([name for name, said in why.items() if said], ["fallback_providers"])
        why = self.why(self.view(json.dumps({"fallback_providers": [one]}), defaults=DEFAULTS))
        self.assertEqual([name for name, said in why.items() if said], ["fallback_providers.1.model"], "a single reserve has no line above it")

    def test_every_side_job_says_what_it_is(self):
        jobs = {task: {"provider": "openai-codex", "model": "gpt-5.6-terra"} for task in ("vision", "title_generation")}
        why = self.why(self.view(json.dumps({"auxiliary": jobs}), defaults=DEFAULTS))
        self.assertEqual([name for name, said in why.items() if said], ["auxiliary.*", "auxiliary.vision.model", "auxiliary.title_generation.model"])

    def test_the_sentence_has_the_marks_of_its_language(self):
        """The section is left as it is for the sake of the values; the sentences are text."""
        for lang in ("fr", "ar"):
            why = self.why(self.view(json.dumps({"compression": {"target_ratio": 0.3}}), lang, DEFAULTS))["compression.target_ratio"]
            self.assertRegex(why, "\u202f;" if lang == "fr" else "\u2066compression\\.tail_mode")

    def test_a_secret_is_on_no_page_and_not_in_the_log(self):
        """All of it in one file, as if the owner had made every mistake at once. The capability map is made from the same file."""
        def add(into, more):
            for key, value in more.items():
                if isinstance(value, dict) and isinstance(into.get(key), dict):
                    add(into[key], value)
                elif isinstance(value, list) and isinstance(into.get(key), list):
                    into[key] += value
                else:
                    into.setdefault(key, value)
        everything: dict = {"mcp_servers": {"feed": {"url": "https://mcp.example.com/sse?k=querysecret", "enabled": True},
                                            "files": {"command": HOME_OF + "bin/serve-files", "enabled": True}}}
        for one in SECRETS.values():
            add(everything, json.loads(json.dumps(one)))
        everything["mcp_servers"].pop("Anna Petrova")       # the capability map calls every server by its name
        (self.home / "config.yaml").write_text(json.dumps(everything), encoding="utf-8")
        log = io.StringIO()
        with mock.patch.object(gen_settings_file, "read_yaml", json.loads), mock.patch.object(gen_connectors, "read_yaml", json.loads), contextlib.redirect_stderr(log), \
                mock.patch("sys.stdin", io.StringIO(json.dumps(DEFAULTS))):
            pages = self.build("--defaults")
        self.assertIn("mcp.example.com", pages["connectors.html"], "which server it is, is still said")
        self.assertIn("serve-files", pages["connectors.html"])
        for name, html in {**pages, "the log": log.getvalue()}.items():
            for needle in NEEDLES:
                self.assertNotIn(needle, markup.unescape(html), name)

    def test_nothing_is_set(self):
        for text in (None, "{}", "null"):
            view = self.view(text)
            self.assertIn("runs on the defaults of Hermes", view)
            self.assertNotIn("<table", view)

    def test_a_file_that_cannot_be_read_is_not_an_empty_one(self):
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            view = self.view('{"model": {"api_key": "abc123shortkey", ')
        self.assertIn("could not be read", view)
        self.assertNotIn("runs on the defaults of Hermes", view)
        self.assertNotIn("abc123shortkey", view + log.getvalue())

    def test_a_python_without_the_library_says_so(self):
        (self.home / "config.yaml").write_text("model: x\n", encoding="utf-8")
        with mock.patch.object(gen_settings_file, "read_yaml", side_effect=ImportError):
            html = self.build()["index.html"]
        self.assertIn("could not be read", re.search(r'id="v-cfg".*?</section>', html, re.S).group(0))

    def test_nothing_is_started_and_nothing_of_the_core_is_imported(self):
        (self.home / "config.yaml").write_text('{"model": {"default": "x"}}', encoding="utf-8")
        before = set(sys.modules)
        cfg = embedded.load(self.data)
        with mock.patch("subprocess.run", side_effect=AssertionError("started")), mock.patch("subprocess.Popen", side_effect=AssertionError("started")), \
                mock.patch.object(gen_settings_file, "read_yaml", json.loads):
            self.assertIn("model", gen_settings_file.view(cfg))
        self.assertFalse({m for m in set(sys.modules) - before if m.split(".")[0] in ("hermes_cli", "agent", "gateway")})

    def test_a_crash_leaves_a_tab_that_says_so(self):
        """The plugin draws the tab from the list of views: one without a page under it is a dead end."""
        with mock.patch.object(gen_settings_file, "rows", side_effect=RuntimeError("abc123shortkey")), contextlib.redirect_stderr(io.StringIO()) as log:
            view = self.view('{"model": 1}')
        self.assertIn("could not be read", view)
        self.assertNotIn("abc123shortkey", view + log.getvalue())

    def test_a_separate_installation_has_the_view_it_had(self):
        with mock.patch.object(gen_settings_file, "view", side_effect=AssertionError("not here")):
            self.assertIn('id="v-cfg"', build.config_map_html(build.Config({"paths": {"venv_python": ""}}), "en"))


@unittest.skipUnless(shutil.which("node"), "the script of the page needs node to run")
class TheSearch(unittest.TestCase):
    """The script of the page (gen_settings_file.JS) on a page of a few rows, typed into and clicked as a reader does."""
    PAGE = [["tbody", [["cfrow", "compression.threshold", "Заменять ли, когда включён счёт"], ["cfrow", "agent.max_turns", "L’adresse d’une clé\u202f; répondre"],
                       ["cfrow", "timezone", "\u2066Hermes\u2069 يحلّ الملخّص"]]],
            ["tbody", [["cfrow cfhd", "auxiliary.*", "Small jobs of a model"], ["cfrow cfin", "auxiliary.vision.model", "Describes pictures"],
                       ["cfrow cfin", "auxiliary.vision.provider", ""], ["cfrow cfin", "auxiliary.title.model", "Gives titles"]]]]
    PROGRAM = """
      const {js, page, steps} = JSON.parse(require("fs").readFileSync(0, "utf8"));
      class Node { constructor(cls, kids = [], text = "") { this.cls = new Set(cls.split(" ")); this.kids = kids; this.text = text; this.dataset = {}; this.attr = {}; this.style = {}; this.on = {};
          kids.forEach(k => { k.up = this; }); const c = this.cls;
          this.classList = {contains: x => c.has(x), remove: x => c.delete(x), toggle: (x, yes = !c.has(x)) => { yes ? c.add(x) : c.delete(x); return yes; }}; }
        get textContent() { return this.text + this.kids.map(k => k.textContent).join(""); }
        setAttribute(k, v) { this.attr[k] = v; }
        addEventListener(what, f) { this.on[what] = f; }
        is(what) { return what === "button[data-show]" ? !!this.dataset.show && this.cls.has("button") : this.cls.has(what.replace(".", "")); }
        querySelectorAll(what) { const last = what.split(" ").pop(); return this.kids.flatMap(k => [...(k.is(last) ? [k] : []), ...k.querySelectorAll(last)]); }
        querySelector(what) { return this.querySelectorAll(what)[0] || null; }
        closest(what) { return this.is(what) ? this : this.up ? this.up.closest(what) : null; } }
      const bodies = page.map(([cls, rows]) => new Node(cls, rows.map(([c, name, said]) => new Node(c, /cfhd/.test(c) ? [new Node("button", [], name), new Node("cfwhy", [], said)] : [], /cfhd/.test(c) ? "" : name + said))));
      const section = new Node("cfsec", bodies); section.open = false;
      const root = new Node("root", [section]), q = new Node("q"), empty = new Node("empty"); root.dataset.show = "changed"; q.value = "";
      require("vm").runInNewContext(js, {document: {getElementById: id => ({cfall: root, cfq: q, cfempty: empty})[id]}, String});
      const button = root.querySelector("button"), state = () => ({
        seen: bodies.flatMap(t => t.kids.filter(r => !r.cls.has("miss") && (!r.cls.has("cfin") || t.cls.has("open") || t.cls.has("found"))).map(r => r.kids.length ? r.kids[0].text : r.textContent.match(/^[a-z_.]+/)[0])),
        list: root.dataset.show, section: section.open, says: button.attr["aria-expanded"] || "false", nothing: empty.style.display === "block"});
      console.log(JSON.stringify(steps.map(step => { if (step === "CLICK") root.on.click({target: button}); else { q.value = step; q.on.input(); } return state(); })));"""

    def go(self, *steps: str) -> list[dict]:
        done = subprocess.run(["node", "-e", self.PROGRAM], input=json.dumps({"js": gen_settings_file.JS, "page": self.PAGE, "steps": steps}),
                              capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_word_is_found_as_people_type_it(self):
        """Nobody types the dots of "включён", the curly apostrophe of "d’une" or the vowel signs of "الملخّص"."""
        for typed, name in {"включен": "compression.threshold", "Включён": "compression.threshold", "счет": "compression.threshold", "d'une cle": "agent.max_turns", "d’une clé": "agent.max_turns",
                            "cle ;": "agent.max_turns", "الملخص": "timezone", "الملخّص": "timezone", "hermes يحل": "timezone", "THRESHOLD": "compression.threshold"}.items():
            self.assertEqual(self.go(typed)[0]["seen"], [name], typed)
        self.assertEqual((self.go("nichts")[0]["seen"], self.go("nichts")[0]["nothing"]), ([], True))

    def test_a_row_inside_a_group_is_shown_with_the_line_above_it(self):
        found, shut, again = self.go("titles", "CLICK", "CLICK")
        self.assertEqual((found["seen"], found["says"], found["list"], found["section"]), (["auxiliary.*", "auxiliary.title.model"], "true", "all", True))
        self.assertEqual((shut["seen"], shut["says"]), (["auxiliary.*"], "false"), "it can be folded")
        self.assertEqual(again["seen"], found["seen"])

    def test_a_group_found_by_its_own_line_opens_whole(self):
        """"model" is in the line above and in two rows of three: the third is not lost."""
        for typed in ("small jobs", "model"):
            found, opened = self.go(typed, "CLICK")
            self.assertEqual((found["seen"], found["says"]), (["auxiliary.*"], "false"), typed)
            self.assertEqual((len(opened["seen"]), opened["says"]), (4, "true"), typed)

    def test_the_page_is_as_it_was_after_the_search(self):
        for before in ((), ("CLICK",)):
            at_first = self.go(*before, "")[-1]
            self.assertEqual(self.go(*before, "titles", "CLICK", "small jobs", "CLICK", "")[-1], at_first)


class Sentences(unittest.TestCase):
    """The sentences themselves (setting_notes.py)."""

    def table(self, lang="en"):
        set_lang(lang)
        self.addCleanup(set_lang, "en")
        return setting_notes.notes()

    def test_they_fit_under_a_name(self):
        """Not the measure of a good sentence, only the end of what the page can take: about three lines in the first column."""
        for lang in i18n.available():
            most = 110 if lang in ("ja", "zh", "zh-hant") else 180
            self.assertEqual([(name, len(said)) for name, said in self.table(lang).items() if len(said) > most], [], lang)

    def test_they_repeat_no_number_of_hermes(self):
        """A default stands beside the sentence and changes with Hermes; a number in the sentence would go on saying the old one."""
        self.assertEqual([(lang, said) for lang in i18n.available() for said in self.table(lang).values() if re.search(r"\d", said)], [])

    def test_a_value_is_named_as_it_is_written_in_the_file(self):
        """Whoever reads "queue waits" looks for queue in the column beside it: a translated value is not there."""
        # an Arabic "and" is written together with the word after it
        values = re.compile(r"(?<![A-Za-z._])(?:manual|smart|off|deny|approve|interrupt|queue|steer|lean|legacy|accumulate|separate|quick|full|local|auto)(?![A-Za-z._])|/new|/undo")
        named = {"approvals.mode", "approvals.cron_mode", "display.busy_input_mode", "compression.tail_mode", "display.tool_progress_grouping", "updates.pre_update_backup",
                 "approvals.destructive_slash_confirm", "auxiliary.curator.model"}
        for lang in i18n.available():
            for name in named:
                self.assertLessEqual(set(values.findall(self.table()[name])), set(values.findall(self.table(lang)[name])), (lang, name))

    def test_a_condition_names_a_setting_that_is_there(self):
        """"Only if streaming.enabled is on": the reader looks for that name on the same page. No translation may lose or change it."""
        for lang in i18n.available():
            for (name, said), english in zip(self.table(lang).items(), self.table().values()):
                named = re.findall(r"[a-z_]+(?:\.[a-z_]+)+", english)
                self.assertEqual(re.findall(r"[a-z_]+(?:\.[a-z_]+)+", said), named, (lang, name))
                self.assertLessEqual(set(named), set(self.table()), name)


if __name__ == "__main__":
    unittest.main()
