"""«Speech recognition»: which model turns speech into text, which one takes over, and who really did it.

The order is what Hermes uses now, not a copy of it in the settings; what the log says is never more than who answered, who refused and when.
"""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from hermes_dashboard import embedded, gen_speech, i18n
from test_other_setups import SetupCase, text

try:
    import yaml  # noqa: F401
    HAS_YAML = True
except ImportError:
    HAS_YAML = False

CHAIN = """stt:
  enabled: true
  # a comment between the keys
  provider: my-chain
  my-chain:
    chain:
      - name: openai
        base_url: https://api.openai.com/v1
        model: whisper-1
        key_env: [VOICE_KEY, OPENAI_API_KEY]
      - name: gemini
        kind: gemini
        model: gemini-helium
        key_env: GEMINI_API_KEY
      - name: tinyasr
        kind: local
        model: en-ru-uk
  openai:
    model: whisper-1
"""
LOG = r"my-chain: (?:wrote (?P<who>[\w-]+) \([^)]*\)|all refused)(?:, before it)?(?:: (?P<refused>.*))?"
VOICE = {"title": "Voice messages", "from": "stt", "log_regex": LOG,
         "about": {"tinyasr": {"note": "on this server", "files": ["data/tinyasr/model.bin"]}}}


@unittest.skipUnless(HAS_YAML, "config.yaml with a nested list needs a YAML library")
class Speech(SetupCase):
    def setUp(self):
        super().setUp()
        self.tables()
        self.yaml(CHAIN)
        (self.home / "logs").mkdir()
        (self.home / "data" / "tinyasr").mkdir(parents=True)
        (self.home / "data" / "tinyasr" / "model.bin").write_bytes(b"x")
        self.set(VOICE)

    def set(self, *chains):
        self.use({"speech": {"chains": list(chains)}})

    def log(self, *records, name="agent.log", module="plugins.my_chain"):
        """(hours ago, what was written)"""
        lines = [f"{datetime.fromtimestamp(self.now - ago * 3600):%Y-%m-%d %H:%M:%S},123 INFO {module}: {said}\n" for ago, said in records]
        (self.home / "logs" / name).write_text("".join(lines), encoding="utf-8")

    def html(self) -> str:
        self.cfg.memo = {}
        return gen_speech.section(self.cfg, gen_speech.collect(self.cfg), i18n.lang())

    def rows(self) -> list[str]:
        return [text(part) for part in self.html().split('<div class="lnk')[1:]]

    def names(self) -> list[str]:
        return [part.split('class="n">')[1].split("<")[0] for part in self.html().split('<div class="lnk')[1:]]


class TheOrder(Speech):
    def test_the_first_model_and_its_reserves_in_the_order_of_config_yaml(self):
        self.assertEqual(self.names(), ["OpenAI whisper-1", "Gemini gemini-helium", "tinyasr en-ru-uk"])
        first, second, third = self.rows()
        self.assertIn("reserve 1", second)
        self.assertIn("reserve 2", third)
        self.assertNotIn("reserve", first)
        self.assertIn("on this server", third)

    def test_another_order_in_config_yaml_is_another_order_on_the_page(self):
        before, gemini = CHAIN.split("      - name: gemini\n")
        gemini, local = gemini.split("      - name: tinyasr\n")
        local, after = local.split("  openai:\n")
        self.yaml(before + "      - name: tinyasr\n" + local + "      - name: gemini\n" + gemini + "  openai:\n" + after)
        self.assertEqual(self.names(), ["OpenAI whisper-1", "tinyasr en-ru-uk", "Gemini gemini-helium"])

    def test_the_chain_of_a_provider_that_is_no_longer_chosen_is_not_shown(self):
        self.yaml(CHAIN.replace("provider: my-chain", "provider: openai"))
        self.assertEqual(self.names(), ["OpenAI whisper-1", "Whisper on this machine"])

    def test_switched_off(self):
        self.yaml(CHAIN.replace("enabled: true", "enabled: false"))
        self.assertIn("switched off", text(self.html()))

    def test_a_broken_config_is_not_known_and_not_an_empty_chain(self):
        self.yaml("stt: [\n")
        shown = text(self.html())
        self.assertIn("config.yaml could not be read", shown)
        self.assertNotIn("no reserve", shown)

    def test_links_nobody_can_read_are_left_out_and_the_rest_stays(self):
        self.yaml("stt:\n  provider: my-chain\n  my-chain:\n    chain:\n      - just a word\n      - {name: groq, model: whisper-large-v3}\n      - {}\n")
        self.assertEqual(self.names(), ["Groq whisper-large-v3"])

    def test_a_key_pasted_in_the_place_of_a_name_does_not_reach_the_page(self):
        self.yaml(CHAIN.replace("model: whisper-1\n        key", "model: https://u:SECRET@host/v1\n        key"))
        self.assertNotIn("SECRET", self.html())
        self.assertNotIn("KEY", self.html())


class AnOrderWrittenByHand(Speech):
    VIDEO = {"title": {"en": "Sound of a video", "ru": "Звук из видео"},
             "steps": [{"name": "Subtitles", "note": "no speech recognition"}, {"name": "Groq", "model": "whisper-large-v3"},
                       {"name": "OpenAI", "model": "whisper-1", "role": "instead of Groq", "note": "only without a key of Groq"}]}

    def test_it_is_shown_as_written_and_says_so(self):
        self.set(self.VIDEO)
        self.assertEqual(self.names(), ["Subtitles", "Groq whisper-large-v3", "OpenAI whisper-1"])
        last = self.rows()[2]
        self.assertIn("instead of Groq", last)
        self.assertNotIn("reserve", last)
        self.assertIn("only without a key of Groq", last)
        self.assertIn("not read from the agent", text(self.html()))

    def test_what_is_read_from_config_yaml_does_not_say_it_was_written_by_hand(self):
        self.assertNotIn("not read from the agent", text(self.html()))

    def test_one_model_has_no_reserve(self):
        self.set({"title": "Thai", "steps": [{"name": "Groq", "model": "whisper-large-v3"}]})
        self.assertIn("no reserve", text(self.html()))

    def test_the_words_of_the_owner_in_the_language_of_the_page(self):
        self.set({**self.VIDEO, "steps": [{"name": {"en": "Subtitles", "ru": "Субтитры"}}, *self.VIDEO["steps"][1:]]})
        self.assertEqual(self.names()[0], "Subtitles")
        i18n.set_lang("ru")
        self.assertIn("Звук из видео", self.html())
        self.assertEqual(self.names()[0], "Субтитры")

    def test_the_model_of_this_server_may_go_first(self):
        """The same model is the last reserve of one chain and the first of another."""
        self.set(VOICE, {"title": "Others", "steps": [{"name": "tinyasr", "model": "en-ru-uk"}, {"name": "Groq", "model": "whisper-large-v3"}],
                         "about": VOICE["about"]})
        (self.home / "data" / "tinyasr" / "model.bin").unlink()
        rows = self.rows()
        self.assertEqual([i for i, row in enumerate(rows) if "files of the model are missing" in row], [2, 3])
        self.assertNotIn("reserve", rows[3])
        self.assertIn("reserve 1", rows[4])


class WhoDidIt(Speech):
    def test_the_reserve_that_answered_last_and_why_the_first_did_not(self):
        self.log((5, "my-chain: wrote openai (whisper-1), 40 characters"),
                 (2, "my-chain: wrote gemini (gemini-helium), before it: openai: HTTP 429 insufficient_quota"))
        first, second, third = self.rows()
        self.assertIn("answered last", second)
        self.assertNotIn("answered last", first + third)
        self.assertRegex(first, r"refused .*no money")
        self.assertNotIn("refused", second + third)

    def test_a_model_that_answers_again_is_not_called_refusing(self):
        self.log((5, "my-chain: wrote gemini (gemini-helium), before it: openai: HTTP 429 insufficient_quota"),
                 (2, "my-chain: wrote openai (whisper-1), 40 characters"))
        first, second, _third = self.rows()
        self.assertNotIn("refused", first)
        self.assertIn("answered last", first)
        self.assertNotIn("answered last", second)

    def test_a_reserve_that_has_answered_since_its_refusal_is_not_called_refusing(self):
        """Gemini refused, then stood in for the first model, and now the first one is back: there is nothing to look into."""
        self.log((5, "my-chain: wrote tinyasr (en-ru-uk), before it: openai: HTTP 500; gemini: HTTP 503"),
                 (4, "my-chain: wrote gemini (gemini-helium), before it: openai: HTTP 500"), (1, "my-chain: wrote openai (whisper-1), 4 characters"))
        self.assertNotIn("refused", " ".join(self.rows()))

    def test_records_of_one_second_are_told_apart_by_their_order(self):
        self.log((1, "my-chain: wrote tinyasr (en-ru-uk), before it: openai: HTTP 500; gemini: HTTP 503"),
                 (1, "my-chain: wrote openai (whisper-1), 4 characters"),
                 (1, "my-chain: wrote gemini (gemini-helium), before it: openai: HTTP 429 insufficient_quota"))
        rows = self.rows()
        self.assertEqual(["answered last" in row for row in rows], [False, True, False])
        self.assertEqual(["refused" in row for row in rows], [True, False, False])

    def test_how_often_each_one_answered(self):
        self.log((6, "my-chain: wrote openai (whisper-1), 4 characters"), (5, "my-chain: wrote openai (whisper-1), 4 characters"),
                 (4, "my-chain: wrote gemini (gemini-helium), before it: openai: ReadTimeout"),
                 (3, "my-chain: all refused: openai: HTTP 500; gemini: HTTP 503; tinyasr: busy"))
        first, second, third = self.rows()
        self.assertRegex(first, r"\b2\b")
        self.assertRegex(second, r"\b1\b")
        self.assertRegex(third, r"\b0\b")
        self.assertRegex(text(self.html()), r"Not recognised by any model: 1\b")

    def test_an_older_file_of_the_log_counts_too(self):
        self.log((30, "my-chain: wrote openai (whisper-1), 4 characters"), name="agent.log.1")
        self.log((1, "something else"))
        self.assertIn("answered last", self.rows()[0])

    def test_a_log_without_a_recognition_says_so(self):
        """Not one voice message in two days is not "all is well", and not a failure either."""
        self.log((40, "hello"), (1, "bye"))
        shown = text(self.html())
        self.assertIn("nothing was recognised since", shown)
        self.assertNotIn("answered last", shown)

    def test_no_log_is_not_a_zero(self):
        """A new agent, or logs that were cleaned away: nobody has answered yet, and nothing is broken."""
        for what in ("no folder", "no file", "an empty file"):
            if what == "no folder":
                (self.home / "logs").rmdir()
            elif what == "no file":
                (self.home / "logs").mkdir()
            else:
                self.log()
            with self.subTest(what):
                self.assertNotRegex(" ".join(self.rows()), r"\b0\b")
                self.assertIn("there is no log of the agent, or it is empty", text(self.html()))
                self.assertNotIn("could not be read", text(self.html()))

    def test_a_log_that_is_closed_is_not_called_empty(self):
        """Also where only an older file of it is: half of the answers would look like all of them."""
        real = Path.open
        for closed in ("agent.log", "agent.log.1"):
            self.log((1, "my-chain: wrote openai (x)"))

            def refuse(path, *a, **kw):
                if path.name == closed:
                    raise PermissionError(13, "closed", str(path))
                return real(path, *a, **kw)
            with self.subTest(closed), mock.patch.object(Path, "open", refuse):
                self.assertNotRegex(" ".join(self.rows()), r"\b[01] recognised")
                self.assertIn("the log could not be read", text(self.html()))

    def test_what_somebody_wrote_in_a_chat_is_not_a_record_of_the_chain(self):
        self.log((1, "user said: my-chain: wrote tinyasr (x)"), module="gateway.run")
        self.assertNotIn("answered last", text(self.html()))

    def test_the_words_of_a_provider_stay_in_the_log(self):
        self.log((1, "my-chain: wrote gemini (gemini-helium), before it: openai: HTTP 401 bad key sk-SECRET <b>x</b>"))
        self.assertNotIn("SECRET", self.html())
        self.assertRegex(self.rows()[0], r"refused .*key")

    def test_a_record_cut_in_the_middle(self):
        self.log((2, "my-chain: wrote openai (whisper-1), 4 characters"))
        with (self.home / "logs" / "agent.log").open("ab") as fh:
            fh.write(b"2026-12-31 04:1\xff\n2026-12-31 04:15:58,553 INFO plugins.my_chain: my-chain: wro")
        self.assertIn("answered last", self.rows()[0])


class TheModelOnThisServer(Speech):
    def test_without_its_files_it_cannot_take_over(self):
        self.assertNotIn("missing", self.rows()[2])
        (self.home / "data" / "tinyasr" / "model.bin").unlink()
        self.assertIn("files of the model are missing", self.rows()[2])
        self.assertIn("pip bad", self.html())


class OnThePage(Speech):
    def test_the_overview_has_it(self):
        self.assertIn("Speech recognition", self.page().split("Voice messages")[0][-400:])
        self.assertIn("tinyasr en-ru-uk", text(self.html_page()))

    def html_page(self) -> str:
        self.page()
        return (self.home / "public" / "index.en.html").read_text(encoding="utf-8") if (self.home / "public" / "index.en.html").is_file() \
            else next((self.home / "public").glob("index*.html")).read_text(encoding="utf-8")

    def test_who_does_not_want_it_takes_it_away(self):
        self.use({"speech": {"chains": []}})
        self.assertEqual(self.html(), "")

    def test_arabic_is_whole(self):
        i18n.set_lang("ar")
        self.log((2, "my-chain: wrote gemini (gemini-helium), before it: openai: HTTP 429 insufficient_quota"))
        shown = text(self.html())
        for english in ("answered last", "refused", "reserve", "Speech recognition", "since"):
            self.assertNotIn(english, shown)


class WithoutAnySetting(Speech):
    """Hermes as it comes: one service in config.yaml, and Whisper on the same machine for a voice message that service has failed."""
    GROQ = "stt:\n  provider: groq\n  groq:\n    model: whisper-large-v3-turbo\n  local:\n    model: small\n"

    def setUp(self):
        super().setUp()
        self.use({})
        self.yaml(self.GROQ)

    def test_the_chosen_service_and_whisper_behind_it(self):
        self.assertIn("Voice messages", text(self.html()))
        self.assertEqual(self.names(), ["Groq whisper-large-v3-turbo", "Whisper on this machine small"])
        first, second = self.rows()
        self.assertNotIn("reserve", first)
        self.assertRegex(second, r"reserve 1 .*if it is installed")

    def test_the_words_of_the_core_tell_who_answered(self):
        self.log((5, "Transcribed voice_1.ogg via Groq API (whisper-large-v3-turbo, lang=en, 40 chars)"),
                 (4, "Transcribed voice_2.ogg via Groq API (whisper-large-v3-turbo, lang=en, 41 chars)"),
                 (2, "Transcribed voice_3.ogg via local whisper (small, lang=en, 3.1s audio)"),
                 (2, "Configured STT failed for /x/voice_3.ogg; recovered with local STT"))
        first, second = self.rows()
        self.assertRegex(first, r"refused .* 2 recognised")
        self.assertRegex(second, r"answered last .* 1 recognised")

    def test_every_service_of_the_core_is_known_by_its_own_words(self):
        for provider, words in (("groq", "Groq API (m, lang=en, 1 chars)"), ("openai", "openai (whisper-1, 1 chars)"), ("deepinfra", "deepinfra (m, 1 chars)"),
                                ("mistral", "Mistral API (m, 1 chars)"), ("xai", "xAI Grok STT (lang=en, 1.0s audio, 1 chars)"), ("gemini", "Gemini (m, 1 chars)"),
                                ("elevenlabs", "ElevenLabs Scribe (scribe_v2, 1 chars)"), ("local", "local whisper (base, lang=en, 1.0s audio)"),
                                ("local", "local STT command (base, 1 chars)")):
            with self.subTest(provider=provider, words=words):
                self.yaml(f"stt:\n  provider: {provider}\n")
                self.log((1, f"Transcribed a file via the web.ogg via {words}"))
                self.assertIn("answered last", self.rows()[0])

    def test_a_command_of_the_owner(self):
        self.yaml("stt:\n  provider: mine\n  mine:\n    type: command\n    command: my-stt {input}\n")
        self.log((1, "Transcribed voice.ogg via command STT provider 'mine' (12 chars)"))
        self.assertIn("answered last", self.rows()[0])

    def test_a_name_of_the_owner_stays_his(self):
        self.use({"speech": {"chains": [{"title": "x", "steps": [{"name": "local", "note": "last"}]}]}})
        self.assertEqual(self.names(), ["local"])
        self.assertIn("last", self.rows()[0])

    def test_nobody_could_and_why(self):
        self.log((3, "Transcribed voice.ogg via Groq API (m, lang=en, 4 chars)"),
                 (1, "Voice transcription failed for /x/v.ogg: Groq STT error (HTTP 429): Rate limit reached for key SECRET"))
        self.assertRegex(self.rows()[0], r"refused .*too many requests")
        self.assertIn("Not recognised by any model: 1", text(self.html()))
        self.assertNotIn("SECRET", self.html())

    def test_whisper_on_this_machine_has_nobody_behind_it(self):
        self.yaml("stt:\n  provider: local\n  local:\n    model: base\n")
        self.assertEqual(self.names(), ["Whisper on this machine base"])
        self.assertIn("no reserve", text(self.html()))

    def test_the_service_before_the_one_of_today_is_not_silence(self):
        """The owner changed the service yesterday: the log is not empty, it speaks of the other one."""
        self.log((20, "Transcribed voice.ogg via openai (whisper-1, 4 chars)"))
        shown = text(self.html())
        self.assertNotIn("nothing was recognised", shown)
        self.assertIn("no longer in the chain: 1", shown)

    def test_nothing_chosen_shows_who_hermes_took(self):
        self.yaml("model:\n  default: x\n")
        self.assertEqual(self.html(), "", "nobody speaks to this agent")
        self.log((1, "Transcribed voice.ogg via local whisper (base, lang=en, 2.0s audio)"))
        self.assertEqual(self.names(), ["Whisper on this machine"])
        self.assertIn("Nothing is chosen", text(self.html()))

    def test_a_failure_of_the_service_before_is_not_one_of_today(self):
        """The core does not write which service has failed. OpenAI did, Whisper stood in, and then the owner chose Groq."""
        failed = "Configured STT failed for /x/v.ogg; recovered with local STT"
        by_whisper = "Transcribed v.ogg via local whisper (small, lang=en, 3.0s audio)"
        for before in ([], [(9, "Transcribed v.ogg via openai (whisper-1, 4 chars)")]):
            with self.subTest(before=before):
                self.log(*before, (5, by_whisper), (5, failed))
                self.assertNotIn("refused", self.rows()[0])
                self.assertIn("chosen at that time failed and Whisper stood in: 1", text(self.html()))

    def test_a_failure_that_names_its_service(self):
        said = "Voice transcription failed for /x/v.ogg: {} STT error (HTTP 401): no"
        self.log((2, said.format("OpenAI")))
        self.assertNotIn("refused", self.rows()[0], "it was OpenAI, and Groq is chosen")
        self.assertIn("Not recognised by any model: 1", text(self.html()))
        self.log((2, said.format("Groq")))
        self.assertRegex(self.rows()[0], r"refused .*key")
        self.yaml("stt:\n  provider: gemini\n")
        self.log((2, said.format("Google Gemini")))
        self.assertRegex(self.rows()[0], r"refused .*key")

    def test_who_was_never_understood_sees_that(self):
        """Nothing is chosen and no voice message has ever been recognised: the one who needs the card most."""
        self.yaml("model:\n  default: x\n")
        self.log((2, "Voice transcription failed for /x/v.ogg: No STT provider available"), (1, "Voice transcription failed for /x/w.ogg: No STT provider available"))
        shown = text(self.html())
        self.assertIn("Nothing is chosen", shown)
        self.assertIn("Not recognised by any model: 2", shown)

    def test_no_empty_card_where_speech_is_off_or_the_config_is_broken(self):
        for broken in ("stt:\n  enabled: false\n  provider: groq\n", "stt: [\n"):
            with self.subTest(broken):
                self.yaml(broken)
                self.assertEqual(self.html(), "")

    def test_a_plugin_whose_answers_hermes_does_not_log(self):
        """The core writes no line for a plugin: "nothing was recognised" would be a guess."""
        self.yaml(CHAIN)
        self.log((1, "something else"))
        self.assertEqual(self.names(), ["OpenAI whisper-1", "Gemini gemini-helium", "tinyasr en-ru-uk"])
        self.assertNotIn("recognised since", text(self.html()))

    def test_the_model_hermes_takes_when_none_is_written(self):
        self.yaml("stt:\n  provider: groq\n")
        self.cfg.defaults = {"stt": {"groq": {"model": "whisper-large-v3-turbo"}, "local": {"model": "base"}}}
        self.assertEqual(self.names(), ["Groq whisper-large-v3-turbo", "Whisper on this machine base"])


class InsideHermes(Speech):
    """The plugin has a settings file of its own; the order of the chains is written once, in that of the separate installation."""
    def load(self, own: dict | None, beside: str | None):
        data = self.home / "plugin-data"
        data.mkdir(exist_ok=True)
        if own is not None:
            (data / "dashboard.json").write_text(json.dumps(own), encoding="utf-8")
        if beside is not None:
            (self.home / "dashboard").mkdir(exist_ok=True)
            (self.home / "dashboard" / "dashboard.json").write_text(beside, encoding="utf-8")
        self.cfg = embedded.load(data)

    def test_the_chains_of_the_separate_installation_are_shown_there_too(self):
        self.load({"agent": {"name": "Bot"}}, json.dumps({"agent": {"name": "Other"}, "speech": {"chains": [AnOrderWrittenByHand.VIDEO]},
                                                          "usage": {"stt_log_regex": "wrote"}}))
        self.assertIn("Sound of a video", text(self.html()))
        self.assertEqual(self.cfg.get("usage.stt_log_regex"), "wrote")
        self.assertEqual(self.cfg.get("agent.name"), "Bot", "nothing else is taken from that file")

    def test_a_file_saved_by_notepad(self):
        self.load(None, "\ufeff" + json.dumps({"speech": {"chains": [AnOrderWrittenByHand.VIDEO]}}))
        self.assertIn("Sound of a video", text(self.html()))

    def test_its_own_come_first(self):
        self.load({"speech": {"chains": [{"title": "Mine", "from": "stt"}]}}, json.dumps({"speech": {"chains": [AnOrderWrittenByHand.VIDEO]}}))
        self.assertIn("Mine", text(self.html()))
        self.assertNotIn("Sound of a video", text(self.html()))

    def test_a_broken_file_beside_does_not_take_the_page(self):
        for beside, card in (("{", True), ("[]", True), ('{"speech": "x"}', True), (None, True), ('{"speech": {"chains": "x"}}', False), ('{"speech": {"chains": ["x"]}}', False)):
            with self.subTest(beside=beside):
                self.load(None, beside)
                page = self.page()
                self.assertIn("Sessions · 7 days", page)
                self.assertEqual("OpenAI whisper-1" in page.split("Speech recognition")[-1] and "Voice messages" in page, card,
                                 "without a word about speech in that file the card of everybody is there")


class TheSettings(Speech):
    def errors(self, *chains) -> str:
        self.set(*chains)
        return " ".join(self.cfg.validate())

    def test_mistakes_are_named_before_the_build(self):
        self.assertEqual(self.errors(VOICE, AnOrderWrittenByHand.VIDEO), "")
        self.assertIn("speech.chains[0]", self.errors({"title": "neither"}))
        self.assertIn("speech.chains[0]", self.errors("a word"))
        self.assertIn("speech.chains[1].log_regex", self.errors(VOICE, {**VOICE, "log_regex": "("}))
        self.assertIn("(?P<who>", self.errors({**VOICE, "log_regex": "wrote"}))
        self.assertIn("speech.chains[0]", self.errors({"title": "x", "steps": ["a word"]}))
        self.use({"speech": {"chains": "a word"}})
        self.assertIn("speech.chains must be a list", " ".join(self.cfg.validate()))
        self.assertEqual(self.html(), "")

    def test_a_mistake_in_one_chain_leaves_the_others_on_the_page(self):
        self.set("a word", {**VOICE, "log_regex": "("}, {"title": "neither"}, {**AnOrderWrittenByHand.VIDEO, "title": "Sound of a video"})
        self.assertIn("Sound of a video", text(self.html()))
        self.assertEqual(len(self.names()), 3)


if __name__ == "__main__":
    unittest.main()
