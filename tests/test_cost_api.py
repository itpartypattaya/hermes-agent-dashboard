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
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hermes_dashboard.collectors import anthropic_cost  # noqa: E402

KEY = "made-up-admin-key"


class TheKey(unittest.TestCase):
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

    def collect(self, endpoint):
        said = io.StringIO()
        with mock.patch.object(anthropic_cost, "ENDPOINT", endpoint), mock.patch.object(anthropic_cost, "CACHE", self.cache), \
                contextlib.redirect_stderr(said):
            self.assertEqual(anthropic_cost.main(), 0)
        return said.getvalue()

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
                self.assertNotIn(KEY, said)


if __name__ == "__main__":
    unittest.main()
