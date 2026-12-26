"""Provider attempts, redacted diagnostics, and input-bound checkpoints."""

import hashlib
import json
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter, sleep

from providers import ProviderError

HERE = Path(__file__).resolve().parent


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def failure_category(exc):
    # Do not copy raw provider messages, scores, tokens or headers into telemetry.
    msg = str(exc).lower()
    if isinstance(exc, ProviderError) and exc.status:
        msg = str(exc.status) + " " + msg
    for kind, tokens in (
        ("timeout", ("timed out", "timeout", "deadline")),
        ("rate_or_quota", ("429", "quota", "rate limit")),
        ("auth", ("401", "403", "sign in", "credentials")),
        ("size_or_context", ("too large", "context length", "413")),
        ("output_limit", ("output limit", "truncated", "incomplete")),
        ("connection", ("connection", "fetch failed", "network")),
        ("provider_server", ("500", "502", "503", "504")),
    ):
        if any(t in msg for t in tokens):
            return kind
    return "unclassified"


def trace_context(client, paths):
    # Record requested settings only. The JS bridge checks the returned session's variant.
    context = {"provider": getattr(client, "provider", None), "requested_model": getattr(client, "model", None),
               "client": type(client).__name__, "python_offered": bool(getattr(client, "tools", False)),
               "limit": getattr(client, "limit", None), "input_sha256": [digest(p.read_bytes()) for p in paths]}
    # Changes to the tool prompt and helper should also invalidate a section.
    context["code_sha256"] = {name: digest((HERE / name).read_bytes())
                              for name in ("pipeline.py", "opencode.mjs", "tool.mjs", "scan_guide.py", "sections.py",
                                           "generation.py", "verification.py", "score_events.py",
                                           "providers.py", "subscription.py", "notation.py", "web/browser.py",
                                           "schema/musicxml.xsd")
                              if (HERE / name).is_file()}
    return context


def request_key(context, prompt):
    return digest((json.dumps(context, sort_keys=True) + prompt).encode())


def restore(prior, path, request_id):
    """A match is only a cache hit. Callers still validate the contents."""
    if not prior:
        return None
    old = Path(prior) / path.name
    try:
        meta = json.loads(old.with_suffix(".checkpoint.json").read_text(encoding="utf8"))
        data = old.read_bytes()
        if (isinstance(meta, dict) and meta.get("request") == request_id
                and meta.get("output") == digest(data)):
            return data.decode("utf8")
    except (OSError, ValueError):
        pass
    return None


def checkpoint(path, request_id, data, reused=False):
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)
    save(path.with_suffix(".checkpoint.json"),
         {"request": request_id, "output": digest(data), "reused": reused})


def generate(client, prompt, files, context, folder, name, phase, action, log, status,
             attempt=1, section="", xml="", rejected="", reading=None):
    """One request. Retry once only on a short explicit provider retry signal."""
    for retry in range(2):
        tag = name + ("-retry" if retry else "")
        work = folder / f"work-{tag}"
        extra = {}
        if getattr(client, "tools", False):
            extra["work"] = work
            work.mkdir()
            if xml:
                (work / "draft.musicxml").write_text(xml, encoding="utf8")
            if reading:
                save(work / "reading.json", reading)
            if rejected:
                (work / "rejected.txt").write_text(rejected, encoding="utf8")
        trace = dict(context, phase=phase, section=section, attempt=attempt, retry=retry,
                     prompt_bytes=len(prompt.encode()), prompt_sha256=digest(prompt.encode()),
                     status="started")
        trace_file = folder / f"generation-{tag}.json"
        save(trace_file, trace)
        start = perf_counter()
        try:
            with log.stage(phase, action) if log else nullcontext():
                raw = client.generate(prompt, files, **extra)
        except Exception as exc:
            trace.update(status="failed", error_type=type(exc).__name__, category=failure_category(exc))
            if isinstance(exc, ProviderError):
                trace.update(http_status=exc.status, request_id=exc.request_id, retry_after=exc.retry_after)
            if retry or not trace.get("retry_after"):
                raise
        else:
            trace.update(status="returned", response_bytes=len(raw.encode()))
            return raw
        finally:
            trace["seconds"] = round(perf_counter() - start, 3)
            if extra:
                log_file = work.with_suffix(".log")
                trace["logged_tool_calls"] = (sum(line.rstrip() == ">>> code" for line in
                    log_file.read_text(encoding="utf8", errors="replace").splitlines()) if log_file.exists() else 0)
            save(trace_file, trace)
        delay = trace["retry_after"]
        status(f"{phase} · provider requested a retry in {delay:g} seconds")
        sleep(delay)
