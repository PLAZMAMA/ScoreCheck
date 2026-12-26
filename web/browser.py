"""Run the desktop pipeline in a browser tab, inside the Pyodide worker (see worker.js).

pipeline.py leaves Python in two places: command() for tools and urllib for the providers.
This module replaces both. Everything else is the desktop code.
"""

import io
import json
import re
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from base64 import urlsafe_b64decode
from pathlib import Path
from time import perf_counter, time
from types import ModuleType
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit

import js
import micropip
import pyodide_js
import pypdfium2
from pyodide.ffi import JsException, run_sync, to_js

import pipeline
from providers import PROVIDERS, Client
from stages import StageLog, conversion_phases

HOMR = "homr==1.0.0"
RESULTS = Path("/results")
score = {}  # the open PDF: path, folder, source and its stage timings


def send(kind, **data):
    js.postMessage(to_js({"kind": kind, **data}, dict_converter=js.Object.fromEntries))


# Tools. Each takes the arguments pipeline.py gives the real program.


def pdfinfo(pdf):
    with pypdfium2.PdfDocument(pdf) as doc:
        return f"Pages: {len(doc)}\n"


def pdftoppm(_png, _scale_to, size, pdf, prefix):
    with pypdfium2.PdfDocument(pdf) as doc:
        for n, page in enumerate(doc, 1):
            image = page.render(scale=int(size) / max(page.get_size())).to_pil()
            image.save(f"{prefix}-{n}.png")


def mscore(_o, pdf, xml):
    # The web build is MuseScore 4.0. It spaces notes wider than current versions, so systems
    # overflow their own breaks and the reflow is reported as wrong notes. Tighten it first.
    imported = musescore("musicxml", xml.read_bytes(), "mscz")
    styled = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(imported)) as old, zipfile.ZipFile(styled, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "score_style.mss":
                data = re.sub(rb"(<minNoteDistance>)[^<]*", rb"\g<1>0.1", data)
                data = re.sub(rb"(<measureSpacing>)[^<]*", rb"\g<1>1.2", data)
            new.writestr(name, data)
    pdf.write_bytes(musescore("mscz", styled.getvalue(), "pdf"))


def musescore(source, data, target):
    return run_sync(js.musescore(source, to_js(data), target)).to_bytes()


def homr(_no_title, pdf):
    if "homr" not in sys.modules:
        run_sync(pyodide_js.loadPackage(to_js(["opencv-python", "typing-extensions"])))
        run_sync(micropip.install(HOMR, deps=False))
        # Imported by homr for title detection and downloads, which are not used here.
        for name in ("requests", "rapidocr", "rapidocr.utils", "rapidocr.utils.output"):
            sys.modules[name] = ModuleType(name)
        sys.modules["rapidocr"].RapidOCR = None
        sys.modules["rapidocr.utils.output"].RapidOCROutput = None
    from homr.main import NoStaffDetectedError, ProcessingConfig, run_homr
    from homr.music_xml_generator import XmlGeneratorArguments
    from homr.pdf_utils import render_pdf_to_image

    config = ProcessingConfig(
        enable_debug=False,
        enable_cache=False,
        write_staff_positions=False,
        read_staff_positions=False,
        selected_staff=-1,
        transformer_use_gpu=False,
        segnet_use_gpu=True,  # the half-size fp16 model
        coreml_encoder=False,
        title_detection=False,
    )
    try:
        run_homr(render_pdf_to_image(str(pdf)), config, XmlGeneratorArguments(False, None, None))
    except NoStaffDetectedError as exc:
        raise RuntimeError(str(exc)) from exc


TOOLS = {"pdfinfo": pdfinfo, "pdftoppm": pdftoppm, "mscore": mscore, "homr": homr}
pipeline.executable = TOOLS.__getitem__
pipeline.command = lambda name, *args, timeout=None: TOOLS[name](*args)


class Fetch:
    """Stands in for the urllib opener in providers.py."""

    def open(self, req, timeout):
        headers = dict(req.header_items())
        if "X-api-key" in headers:  # Anthropic refuses browser calls without this
            headers["anthropic-dangerous-direct-browser-access"] = "true"
        options = {
            "method": req.get_method(),
            "headers": headers,
            "body": req.data and req.data.decode(),
            "redirect": "error",
        }
        try:
            response = run_sync(
                js.request(
                    req.full_url, to_js(options, dict_converter=js.Object.fromEntries), timeout
                )
            )
        except JsException as exc:
            raise RuntimeError(
                f"Your browser could not reach {urlsplit(req.full_url).netloc}. If you use Privacy Badger or "
                f"another blocker, turn it off for this page and try again. Otherwise check your connection.\n{exc}"
            ) from exc
        body = response.body.to_bytes()
        if not response.ok:
            text = body.decode(errors="replace")
            reason = text if text.startswith("{") else response.reason or text  # HTTP/2 has no reason
            raise HTTPError(req.full_url, response.status, reason, {}, io.BytesIO(body))
        if req.data and b'"stream": true' in req.data:  # OpenAI may not label the stream as one
            body = json.dumps(finished(body)).encode()
        return io.BytesIO(body)


urllib.request.build_opener = lambda *_: Fetch()


def finished(stream):
    """An OpenAI event stream as the single response it would be without streaming."""
    text = ""
    for line in stream.splitlines():
        if not re.match(rb"data: *\{", line):
            continue
        event = json.loads(line[5:])
        kind = event["type"]
        if kind == "response.output_text.delta":
            text += event["delta"]
        elif kind in ("response.completed", "response.incomplete"):
            content = [{"type": "output_text", "text": text}]
            return {"status": kind.removeprefix("response."), "output": [{"content": content}]}
        elif kind in ("response.failed", "error"):
            error = event.get("response", event).get("error") or event
            raise RuntimeError(f"OpenAI stopped. {error.get('message') or ''} ({error.get('code')})")
    if not text:
        raise RuntimeError(f"OpenAI sent no answer. Its reply began: {stream[:300].decode(errors='replace')!r}")
    raise RuntimeError("OpenAI's answer broke off. Try again.")


# ChatGPT plan. app.js opens the sign-in window and passes its code here.
# https://developers.openai.com/siwc/token-sharing-open-source

account = {}  # client, key, refresh, expires. In memory: OpenAI bars tokens from browser storage
route = "https://"  # or serve.py's relay


def oauth(path, **form):
    return Fetch().open(
        urllib.request.Request(
            route + "auth.openai.com/api/accounts/oauth/" + path,
            urlencode(form).encode(),
            {"Content-Type": "application/x-www-form-urlencoded"},
        ),
        timeout=25,
    )


def tokens(client, **grant):
    try:
        reply = json.load(oauth("token", client_id=client, resource=PROVIDERS["OpenAI"][0], **grant))
    except HTTPError as exc:
        if exc.code in (400, 401):
            forget()
        raise RuntimeError(f"ChatGPT refused the sign-in (HTTP {exc.code}). Try again.") from None
    account.update(
        client=client,
        key=reply["access_token"],
        refresh=reply["refresh_token"],
        expires=time() + reply["expires_in"],
    )
    return reply


def forget():
    account.clear()
    send("signedout")


class ChatGPT(Client):
    """OpenAI's API on the user's plan, which must stream and takes no output limit.

    Always GPT-6.3 Astra at medium effort. index.html and app.js tell the user so.
    """

    def __init__(self):
        super().__init__("OpenAI", account["key"], "gpt-6.3-astra", 32768)
        self.url = self.url.replace("https://", route)

    def request(self, path, data=None):
        if account["expires"] < time() + 300:
            tokens(account["client"], grant_type="refresh_token", refresh_token=account["refresh"])
        self.key = account["key"]
        if not data:
            return super().request(path)
        data.update(stream=True, reasoning={"effort": "medium"})
        del data["max_output_tokens"]
        try:
            return super().request(path, data)
        except RuntimeError as exc:
            if any(sign in str(exc) for sign in ("HTTP 429", "usage_limit", "rate_limit", "quota")):
                raise RuntimeError(
                    "You reached a ChatGPT usage limit, either your plan's or the one set for this app. "
                    f"Check it under Manage usage, or choose homr only.\n{exc}"
                ) from None
            raise RuntimeError(f"GPT-6.3 Astra at medium effort did not work. {exc}") from None

    def available(self):
        return any(m["slug"] == self.model for m in self.request("/models")["models"])


# Actions. worker.js calls these with the message from the page.


def notify(snapshot):
    rows, active = snapshot
    send("times", rows=rows, elapsed=None if active is None else perf_counter() - active)


def status(text):
    send("status", text=text)


def images(paths):
    return [p.read_bytes() for p in paths]


def open_pdf(name, data):
    shutil.rmtree(RESULTS, ignore_errors=True)
    score.clear()
    folder = RESULTS / "score"
    folder.mkdir(parents=True)
    pdf = RESULTS / "input.pdf"
    pdf.write_bytes(data.to_bytes())
    status("Rendering pages and extracting notation…")
    log = StageLog(folder, ["Source"], notify)
    try:
        files, evidence = pipeline.pages(pdf, folder / "source", log)
    finally:
        log.finish()
    score.update(pdf=pdf, folder=folder, source=(files, evidence), rows=log.rows)
    bars = sum(len(s["bars"]) - 1 for page in evidence for s in page["systems"])
    send("source", name=name, pages=images(files), bars=bars)


def models(provider, key):
    send("models", models=Client(provider, key, "", 32768).models())


def signin(client, code, verifier, redirect, nonce):
    global route
    route = run_sync(js.findRelay())
    reply = tokens(
        client,
        grant_type="authorization_code",
        code=code,
        code_verifier=verifier,
        redirect_uri=redirect,
    )
    # Straight from OpenAI over TLS, which OpenID Connect accepts instead of a signature check.
    payload = reply["id_token"].split(".")[1]
    claims = json.loads(urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    if claims.get("nonce") != nonce or claims.get("aud") not in (client, [client]):
        forget()
        raise RuntimeError("ChatGPT answered a different sign-in. Try again.")
    if "chatgpt.tokens.use.direct" not in reply["scope"].split():
        forget()
        raise RuntimeError("Signed in, but without permission to use your ChatGPT plan. Try again and allow it.")
    send("signedin", client=client, email=claims.get("email", ""), available=ChatGPT().available())


def signout():
    old = dict(account)
    forget()
    try:
        oauth("revoke", token=old["refresh"], token_type_hint="refresh_token", client_id=old["client"])
    except (HTTPError, RuntimeError):
        raise RuntimeError(
            "Signed out here, but ChatGPT did not confirm it. Disconnect ScoreCheck in ChatGPT's settings."
        ) from None
    status("Signed out of ChatGPT.")


def convert(provider, key, model, limit, verify_scan=False):
    if not provider:
        run(["Draft"])
        return
    client = ChatGPT() if provider == "ChatGPT" else Client(provider, key, model, limit)
    client.verify_scan = verify_scan
    run(conversion_phases(client), client=client)


def compare(data):
    xml = RESULTS / "input.musicxml"
    xml.write_bytes(data.to_bytes())
    run(["Local"], local=xml)


def run(phases, client=None, local=None):
    send("newrun")
    out = Path(tempfile.mkdtemp(prefix="run-", dir=score["folder"]))
    log = StageLog(out, phases, notify, score["rows"])
    try:
        for title, result in pipeline.run_passes(
            out, score["source"], client, local, status, log, score["pdf"]
        ):
            if not result["validated"]:
                raise RuntimeError(result["report"]["validationError"])
            send(
                "result",
                title=title,
                xml=(out / title.lower() / "score.musicxml").read_bytes(),
                pages=images(result["pages"]),
                diff=images(result["diff"]),
                differences=pipeline.difference_count(result["report"]),
                timing=len(result["report"][0].get("scoreTimingWarnings", [])),
            )
    finally:
        log.finish()
    review = result.get("review", {}).get("status", "").replace("_", " ")
    status(("Review · " + review + ". " if review else "")
           + "Finished. Review the renders, then download your files.")


def archive():
    path = shutil.make_archive("/tmp/results", "zip", score["folder"])
    send("archive", data=Path(path).read_bytes())


ACTIONS = {
    "open": open_pdf,
    "models": models,
    "signin": signin,
    "signout": signout,
    "convert": convert,
    "compare": compare,
    "archive": archive,
}


def handle(message):
    try:
        ACTIONS[message.action](*message.args)
    except Exception as exc:  # noqa: BLE001 - show worker failures in the page
        send("error", text=str(exc) or type(exc).__name__)
    finally:
        send("done")


send("ready", providers={n: {"model": p[2], "keys": p[3]} for n, p in PROVIDERS.items()})
