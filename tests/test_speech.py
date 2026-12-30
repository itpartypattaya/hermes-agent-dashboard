"""«Speech recognition»: which model turns speech into text, which one takes over, and who really did it.

The order is what Hermes uses now, not a copy of it in the settings; what the log says is never more than who answered, who refused and when.
"""
from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from hermes_dashboard import gen_speech, i18n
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
        self.assertEqual(self.names(), ["OpenAI whisper-1"])
        self.assertIn("no reserve", text(self.html()))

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
        shown = self.rows()
        self.assertNotRegex(" ".join(shown), r"\b0\b")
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

    def test_who_has_not_asked_for_it_sees_nothing_new(self):
        self.use({})
        self.assertEqual(self.html(), "")

    def test_arabic_is_whole(self):
        i18n.set_lang("ar")
        self.log((2, "my-chain: wrote gemini (gemini-helium), before it: openai: HTTP 429 insufficient_quota"))
        shown = text(self.html())
        for english in ("answered last", "refused", "reserve", "Speech recognition", "since"):
            self.assertNotIn(english, shown)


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
