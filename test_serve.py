"""Offline checks for the web app's local server. OpenAI is simulated."""

import io
import sys
import unittest
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).parent / "web"))
import serve


class Quiet(serve.Handler):
    def log_message(self, *args):
        pass


class Relay(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=Path(__file__).parent))
        Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def ask(self, path, answer, body=None, headers={}):
        url = f"http://127.0.0.1:{self.server.server_port}{path}"
        with patch("serve.urlopen", side_effect=[answer]) as openai:
            try:
                reply = urlopen(Request(url, body, headers))
            except HTTPError as exc:
                reply = exc
            with reply:
                return reply.status, reply.read(), openai.call_args and openai.call_args.args[0]

    def test_relay(self):
        def openai(status, body):
            return HTTPError("", status, "", {"Content-Type": "text/event-stream"}, io.BytesIO(body))

        big = b"data: {}\n\n" * 50000
        headers = {"Authorization": "Bearer key", "Cookie": "private", "Content-Type": "application/json"}
        status, body, sent = self.ask("/openai/api.openai.com/v1/responses", openai(200, big), b"{}", headers)
        self.assertEqual((status, body), (200, big))
        self.assertEqual((sent.full_url, sent.data), ("https://api.openai.com/v1/responses", b"{}"))
        self.assertEqual(sent.get_header("Authorization"), "Bearer key")
        self.assertEqual(sent.get_header("Content-type"), "application/json")
        self.assertFalse(sent.has_header("Cookie"))
        self.assertEqual(self.ask("/openai/", openai(401, b"no key"))[:2], (401, b"no key"))
        self.assertEqual(self.ask("/openai/", URLError("offline"))[0], 502)

    def test_homr_models(self):
        zipped = HTTPError("", 200, "", {"Content-Type": "application/zip"}, io.BytesIO(b"PK"))
        status, body, sent = self.ask("/models/segnet_1-fp16.zip", zipped)
        self.assertEqual((status, body), (200, b"PK"))
        self.assertEqual(sent.full_url, serve.MODELS + "segnet_1-fp16.zip")
        for path in ("/models/x.onnx", "/models/../x.zip", "/models/a/b.zip", "/models/x.zip?y"):
            self.assertEqual(self.ask(path, None)[::2], (404, None))

    def test_nothing_else_is_relayed(self):
        for path in ("/openai/example.com/", "/openai/api.openai.com/v1/files", "/openai/api.openai.com/v1/models?x"):
            self.assertEqual(self.ask(path, None)[::2], (404, None))
        self.assertEqual(self.ask("/web/index.html", None, b"x")[::2], (404, None))
        self.assertEqual(self.ask("/web/index.html", None)[0], 200)


if __name__ == "__main__":
    unittest.main()
