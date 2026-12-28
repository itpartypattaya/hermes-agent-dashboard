"""The admin key of Anthropic goes to Anthropic and nowhere else.

The key opens the billing of a whole organisation. Python's own opener follows a redirect and repeats every header of the
request at the new address, the key included, whoever that address belongs to.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hermes_dashboard.collectors import anthropic_cost  # noqa: E402

KEY = "made-up-admin-key"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="hd-test-")
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "anthropic_cost.json"
        env = mock.patch.dict(os.environ, {"ANTHROPIC_ADMIN_KEY": KEY, "NO_PROXY": "*", "no_proxy": "*"})
        env.start()
        self.addCleanup(env.stop)
        for name in ("HERMES_DASHBOARD_ANTHROPIC_ADMIN_KEY", "HERMES_DASHBOARD_ANTHROPIC_COST_CSV"):
            os.environ.pop(name, None)

    def server(self, answer):
        """An address of its own on this machine; gives it and the list of keys that were sent there."""
        keys = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                keys.append(self.headers.get("x-api-key"))
                answer(self)

            def log_message(self, *args):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{srv.server_port}/cost_report", keys

    @staticmethod
    def bill(handler):
        day = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")
        body = json.dumps({"data": [{"starting_at": day, "results": [{"amount": "250"}]}], "has_more": False}).encode()
        handler.send_response(200)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def refuses(self, code, message="", location=None):
        """An address that answers with an error in the form Anthropic gives it."""
        def answer(handler):
            body = json.dumps({"error": {"message": message}}).encode()
            handler.send_response(code)
            if location:
                handler.send_header("Location", location)
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)
        return self.server(answer)[0]

    def known(self, usd, days_ago, source="admin_api"):
        self.cache.write_text(json.dumps({"source": source, "usd_30d": usd, "data_through": self.day(days_ago)}), encoding="utf-8")

    def export(self, usd, days_ago):
        """A bill downloaded by hand, as the settings page stores it."""
        (self.cache.parent / "anthropic_cost_export.csv").write_text(
            f"usage_date_utc,model,token_type,cost_usd\n{self.day(days_ago)},claude-x,output,{usd}\n", encoding="utf-8")

    def shown(self):
        bill = json.loads(self.cache.read_text(encoding="utf-8"))
        return bill["source"], bill["usd_30d"]

    @staticmethod
    def day(days_ago):
        return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%d")

    def collect(self, endpoint):
        said = io.StringIO()
        with mock.patch.object(anthropic_cost, "ENDPOINT", endpoint), mock.patch.object(anthropic_cost, "CACHE", self.cache), \
                contextlib.redirect_stderr(said):
            self.assertEqual(anthropic_cost.main(), 0)
        return said.getvalue()


class TheKey(Case):
    def test_the_bill_is_read_with_the_key(self):
        endpoint, keys = self.server(self.bill)
        self.collect(endpoint)
        self.assertEqual(keys, [KEY])
        self.assertEqual(json.loads(self.cache.read_text(encoding="utf-8"))["usd_30d"], 2.5)

    def test_a_redirect_does_not_take_the_key_along(self):
        for code in (301, 302, 303, 307, 308):
            with self.subTest(code=code):
                other, taken = self.server(self.bill)

                def away(handler, code=code, other=other):
                    handler.send_response(code)
                    handler.send_header("Location", other)
                    handler.send_header("Content-Length", "0")
                    handler.end_headers()

                endpoint, _keys = self.server(away)
                self.cache.write_text('{"usd_30d": 7}', encoding="utf-8")
                said = self.collect(endpoint)
                self.assertEqual(taken, [], "somebody else's address was asked")
                self.assertEqual(self.cache.read_text(encoding="utf-8"), '{"usd_30d": 7}', "the last known bill stays")
                self.assertIn(str(code), said)      # the log says why the bill is not renewed
                self.assertIn("redirect", said)
                self.assertNotIn(KEY, said)

    def test_a_redirect_to_no_address_is_still_called_one(self):
        said = self.collect(self.refuses(302, location="http://[::1"))
        self.assertIn("302", said)
        self.assertIn("redirect", said)

    def test_the_log_never_holds_the_key(self):
        """build.log is a file people paste into a question. The reason of a refusal stays readable in it."""
        for code in (302, 400, 401):
            with self.subTest(code=code):
                said = self.collect(self.refuses(code, f"no access for {KEY} to this", location="http://127.0.0.1:9/"))
                self.assertIn(str(code), said)
                self.assertNotIn(KEY, said)
        self.assertIn("no access for", said)

    def test_a_key_pasted_with_a_line_break_is_not_logged(self):
        """Python refuses such a header and quotes it whole in the error."""
        with mock.patch.dict(os.environ, {"ANTHROPIC_ADMIN_KEY": "made-up\nadmin-key"}):
            said = self.collect(self.refuses(400))
        self.assertIn("cost_report", said)
        self.assertNotIn("made-up", said)
        self.assertNotIn("admin-key", said)

    def test_a_refusal_leaves_no_connection_open(self):
        for code in (302, 400):
            with self.subTest(code=code):
                errors, real = [], urllib.error.HTTPError

                class Kept(real):
                    def __init__(self, *args):
                        super().__init__(*args)
                        errors.append(self)
                with mock.patch.object(urllib.request, "HTTPError", Kept):
                    self.collect(self.refuses(code, location="http://127.0.0.1:9/"))
                self.assertEqual([e.closed for e in errors], [True])


class TheLastBill(Case):
    """What the page shows when Anthropic gives no answer and there is also a bill downloaded by hand."""

    def test_an_older_export_does_not_replace_it(self):
        for code in (302, 500):
            with self.subTest(code=code):
                self.known(700, days_ago=1)
                self.export(20, days_ago=9)
                self.collect(self.refuses(code))
                self.assertEqual(self.shown(), ("admin_api", 700))

    def test_an_export_that_reaches_further_does(self):
        """The key was withdrawn a week ago, and the owner downloads the bill instead."""
        self.known(700, days_ago=7)
        self.export(20, days_ago=1)
        self.collect(self.refuses(401))
        self.assertEqual(self.shown(), ("csv", 20))

    def test_a_new_export_replaces_the_one_before(self):
        self.known(700, days_ago=1, source="csv")
        self.export(20, days_ago=1)
        self.collect(self.refuses(401))
        self.assertEqual(self.shown(), ("csv", 20))

    def test_without_a_bill_the_export_is_shown(self):
        self.export(20, days_ago=9)
        self.collect(self.refuses(401))
        self.assertEqual(self.shown(), ("csv", 20))

    def test_a_damaged_cache_does_not_stop_the_export(self):
        for text in ("", "{", "[]", '{"source": "admin_api", "data_through": null}'):
            with self.subTest(text=text):
                self.cache.write_text(text, encoding="utf-8")
                self.export(20, days_ago=9)
                self.collect(self.refuses(401))
                self.assertEqual(self.shown(), ("csv", 20))


if __name__ == "__main__":
    unittest.main()
