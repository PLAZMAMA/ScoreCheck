"""ScoreCheck without the window, for scripts and agents.

stdout is one JSON object; progress goes to stderr. Exit 0 on success, 1 on failure, 2 on bad usage.
"""

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from pipeline import difference_count, pages, run_passes
from providers import PROVIDERS, Client
from stages import StageLog, conversion_phases
from subscription import OpenCodeProvider, Subscription


def say(message):
    print(message, file=sys.stderr, flush=True)


def client(args):
    if args.mode == "opencode":
        return OpenCodeProvider(args.provider, args.model)
    if args.provider not in PROVIDERS:
        raise ValueError("--provider must be one of: " + ", ".join(PROVIDERS))
    if args.mode == "subscription":
        return Subscription(args.provider, args.model)
    # The key comes only from the environment, so it never shows in process lists.
    model = args.model or PROVIDERS[args.provider][2]
    return Client(args.provider, "", model, args.max_tokens)


def convert(args, result):
    pdf = Path(args.pdf).resolve()
    output = Path(args.output).resolve() if args.output else None
    # Fail before any billable request.
    if not pdf.is_file():
        raise ValueError(f"No such PDF: {pdf}")
    if output and (output.exists() or not output.parent.is_dir()):
        raise ValueError(f"--output exists or its folder does not: {output}")
    if args.mode != "api" and not args.model:
        raise ValueError("--model is required. List choices with the models command.")
    api = client(args)
    api.verify_scan = args.verify_scan
    if args.resume_from:
        prior = Path(args.resume_from).resolve() / "corrected"
        if not prior.is_dir() and not (args.verify_scan and (prior.parent / "reading").is_dir()):
            raise ValueError("--resume-from needs a prior run folder containing corrected/ or a scan reading")
        api.resume_from = prior

    base = Path(args.out_dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="score-", dir=base))
    result["run_dir"] = str(out)
    log = StageLog(out, ["Source", *conversion_phases(api)], lambda _: None)
    try:
        say("Rendering pages and extracting notation…")
        source = pages(pdf, out / "source", log)
        log.finish("Source")
        for title, r in run_passes(out, source, api, status=say, log=log, pdf=pdf):
            if not r["validated"]:
                raise RuntimeError(r["report"]["validationError"])
            result["stage"] = title.lower()
            result["musicxml"] = str(out / title.lower() / "score.musicxml")
    finally:
        log.finish()
    result["differences"] = difference_count(r["report"])
    result["timing_warnings"] = r["report"][0].get("scoreTimingWarnings", [])
    if "review" in r:
        report = r["review"]
        result["review"] = {k: report[k] for k in ("status", "counts", "requested", "error", "failed_step") if k in report}
    if output:
        shutil.copyfile(result["musicxml"], output)
        result["musicxml"] = str(output)


def models(args, result):
    if args.mode == "opencode" and not args.provider:
        result["providers"] = OpenCodeProvider("").catalog()
    else:
        result["models"] = client(args).models()


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--mode",
        choices=("subscription", "api", "opencode"),
        default="subscription",
        help="how to reach the model (default: subscription through OpenCode)",
    )
    common.add_argument(
        "--provider",
        default="",
        help="OpenAI, Google or Anthropic; a provider ID in opencode mode",
    )
    common.add_argument("--model", default="", help="vision model ID; add #effort for a reasoning effort, such as #xhigh (not in api mode)")
    common.add_argument(
        "--max-tokens", type=int, default=32768, help="api mode output budget"
    )
    parser = argparse.ArgumentParser(
        prog="scorecheck",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser(
        "convert",
        parents=[common],
        help="PDF to MusicXML: homr draft, then model correction",
        description="Sends the score to the provider without asking. Requests may be billable. "
        "api mode reads OPENAI_API_KEY, GEMINI_API_KEY or ANTHROPIC_API_KEY. Can take several minutes.",
    )
    c.add_argument("pdf")
    c.add_argument("--verify-scan", action="store_true",
                   help="Read each original page independently and review flagged measures after rendering. Uses extra provider calls.")
    c.add_argument("--resume-from", help="Reuse matching page readings and validated corrections from a prior run folder.")
    c.add_argument("-o", "--output", help="also copy the final MusicXML here")
    c.add_argument("--out-dir", default=str(Path.home() / "Documents" / "ScoreCheck"))
    c.set_defaults(run=convert)
    m = sub.add_parser("models", parents=[common], help="list model IDs")
    m.set_defaults(run=models)
    args = parser.parse_args(argv)

    result = {"ok": True}
    try:
        args.run(args, result)
    except Exception as exc:  # noqa: BLE001 - every failure must reach the caller as JSON
        result.update(ok=False, error=str(exc) or type(exc).__name__)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
