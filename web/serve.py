"""Serve the web app on this computer and open it: python3 web/serve.py"""

import re
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

URL = "http://127.0.0.1:8765/web/"  # ChatGPT returns a sign-in to 127.0.0.1, not to localhost
# Privacy Badger and other blockers stop a page from reaching OpenAI, so ChatGPT requests go through here.
RELAY = "/openai/"
OPENAI = (
    "auth.openai.com/api/accounts/oauth/token",
    "auth.openai.com/api/accounts/oauth/revoke",
    "api.openai.com/v1/models",
    "api.openai.com/v1/responses",
)
MODELS = "https://github.com/liebharc/homr/releases/download/onnx_checkpoints/"


class Handler(SimpleHTTPRequestHandler):
    cache = "no-cache"  # or browsers keep showing an old version

    def end_headers(self):
        self.send_header("Cache-Control", self.cache)
        super().end_headers()

    def do_GET(self):
        if self.path.startswith(RELAY):
            self.relay()
        elif model := re.fullmatch(r"/models/([\w-]+\.zip)", self.path):  # for site/, as site/server.js does
            self.pass_on(Request(MODELS + model[1]), "public, max-age=31536000, immutable")
        else:
            super().do_GET()

    def do_POST(self):
        self.relay(self.rfile.read(int(self.headers["Content-Length"] or 0)))

    def relay(self, body=None):
        target = self.path.removeprefix(RELAY)
        if target == "":  # browser.py asks whether this relay works
            target, body = "api.openai.com/v1/models", None
        if target not in OPENAI:
            self.send_error(404)
            return
        headers = {k: self.headers[k] for k in ("Authorization", "Content-Type") if k in self.headers}
        self.pass_on(Request("https://" + target, body, {"User-Agent": "ScoreCheck", **headers}))

    def pass_on(self, request, cache="no-cache"):
        try:
            reply = urlopen(request, timeout=600)
        except HTTPError as exc:
            reply = exc
        except OSError as exc:
            self.send_error(502, f"Could not reach {request.host}", str(exc))
            return
        with reply:
            if reply.status == 200:
                self.cache = cache
            self.send_response(reply.status)
            self.send_header("Content-Type", reply.headers.get("Content-Type", ""))
            self.end_headers()
            while part := reply.read1(65536):  # as it arrives: answers stream for minutes
                self.wfile.write(part)


def main():
    handler = partial(Handler, directory=Path(__file__).resolve().parents[1])
    with ThreadingHTTPServer(("127.0.0.1", 8765), handler) as server:
        print(f"ScoreCheck is at {URL} until you press Ctrl+C.", flush=True)
        webbrowser.open(URL)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
