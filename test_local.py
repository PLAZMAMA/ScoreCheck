"""Offline smoke test. Supply a PDF and corresponding MusicXML on the command line."""

import re
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import cli
from PIL import Image

from pipeline import MAX_ATTEMPTS, fix_ornaments, long_edge, pages, run_pass, run_passes
from providers import PROVIDERS, Client


# The fake returns a whole score every time. Section replay is tested separately.
@patch("sections.MAX_BYTES", 10**9)
def smoke(pdf, xml):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        source = pages(pdf.resolve(), out / "source")
        raw = xml.read_text(encoding="utf8")
        # A scan keeps its own pixels up to 4000. Anything else is drawn at 200 dpi.
        for size, dpi, edge in (((850, 1100), 100, 2200), ((1700, 2200), 200, 2200), ((2550, 3300), 300, 3300), ((5100, 6600), 600, 4000)):
            Image.new("L", size, 255).save(out / "scan.pdf", resolution=dpi)
            assert long_edge(out / "scan.pdf") == edge
        with Image.open(source[0][0]) as page:
            assert max(page.size) == long_edge(pdf)
        client = Client("OpenAI", "fake", "test", 32768)

        # Simulate provider transport only. Both real XML files pass through MuseScore.
        def reply(route, data):
            return {"output": [{"content": [{"type": "output_text", "text": raw}]}]}

        bad_mordent = b"<a><notations><articulations><mordent/></articulations></notations></a>"
        assert "<ornaments><mordent/></ornaments>" in fix_ornaments(bad_mordent)
        # homr is simulated too; the draft must not touch the provider.
        with (
            patch.object(client, "request", side_effect=reply) as fake,
            patch("pipeline.homr", return_value=raw),
        ):
            first = run_pass(out / "one", source, client, pdf=pdf)
            assert fake.call_count == 0
            second = run_pass(out / "two", source, client, first)
            assert first["pages"] and second["pages"]
            assert fake.call_count == 1
            content = fake.call_args.args[1]["input"][0]["content"]
            vector = all(any(s.get("events") for s in pg.get("systems", [])) for pg in source[1])
            assert len(content) == 1 + len(source[0]) + len(first["pages"]) + (len(first["diff"]) if vector else 0)
            assert "<score-partwise" in content[0]["text"]
            if vector:
                assert "changedPixelPercent" in content[0]["text"]
            else:
                assert "Source vector extraction is incomplete" in content[0]["text"]
                assert "eventDifferences" not in content[0]["text"]
            print("Comparison:", second["report"])
        for p in PROVIDERS:
            c = Client(p, "fake", "test", 8192)
            sample = {
                "OpenAI": reply(None, None),
                "Anthropic": {"content": [{"text": raw, "type": "text"}]},
                "Google": {"candidates": [{"content": {"parts": [{"text": raw}]}}]},
            }[p]
            with patch.object(c, "request", return_value=sample):
                assert c.generate("test", source[0]) == raw
        with patch.object(client, "generate", side_effect=["<bad>", raw]) as retry:
            repaired = run_pass(out / "repaired", source, client, first)
            assert repaired["validated"] and repaired["pages"]
            assert "Validation errors:" in retry.call_args.args[0]
            assert retry.call_args.args[1][: len(source[0])] == source[0]
        # A client with tools gets a work folder: the draft, then also the rejected answer.
        works = []

        def with_tools(prompt, files, work):
            works.append({p.name: p.read_text(encoding="utf8") for p in work.iterdir()})
            return "<bad>" if len(works) == 1 else raw

        with (
            patch.object(client, "tools", True, create=True),
            patch.object(client, "generate", side_effect=with_tools),
        ):
            assert run_pass(out / "tools", source, client, first)["validated"]
        assert works == [
            {"draft.musicxml": first["xml"]},
            {"draft.musicxml": first["xml"], "rejected.txt": "<bad>"},
        ]
        with patch.object(client, "generate", return_value="<bad>") as failed:
            run_pass(out / "bad-correction", source, client, first)
            assert failed.call_count == MAX_ATTEMPTS
            failed.reset_mock()
            failed.return_value = re.sub(r"<voice>\d+</voice>", "", raw)
            run_pass(out / "untagged", source, client, first)
            assert failed.call_count == MAX_ATTEMPTS
            assert not (out / "untagged/score.musicxml").exists()
            failed.return_value = "<bad>"
            failed.reset_mock()
            with patch("pipeline.homr", return_value="<bad>") as broken:
                bad = run_pass(out / "bad", source, client, pdf=pdf)
                assert broken.call_count == 1 and failed.call_count == MAX_ATTEMPTS
        with (
            patch("pipeline.homr", return_value="<bad>"),
            patch.object(client, "generate", return_value=raw) as fallback,
        ):
            saved = run_pass(out / "fallback", source, client, pdf=pdf)
            assert saved["validated"] and fallback.call_count == 1
            assert "Validation errors:" in fallback.call_args.args[0]
            assert fallback.call_args.args[1] == source[0]
            assert "validationError" in bad["report"]
            try:
                run_pass(out / "forbidden", source, client, bad)
            except ValueError as error:
                assert "validated" in str(error)
            else:
                raise AssertionError("Invalid draft reached correction")
        # Without a model there is only homr's draft, and no second attempt.
        for name, draft in (("alone", raw), ("alone-bad", "<bad>")):
            with patch("pipeline.homr", return_value=draft):
                passes = list(run_passes(out / name, source, None, pdf=pdf))
            assert [title for title, _ in passes] == ["Draft"]
            assert passes[0][1]["validated"] == (draft == raw)
        assert "after 1 attempt" in passes[0][1]["report"]["validationError"]
        args = ["convert", str(pdf), "--mode", "api", "--provider", "OpenAI"]
        args += ["--out-dir", str(out / "cli"), "-o", str(out / "final.musicxml")]
        with (
            patch.dict("os.environ", {"OPENAI_API_KEY": "fake"}),
            patch("pipeline.homr", return_value=raw),
            patch.object(Client, "generate", return_value=raw) as model,
        ):
            assert cli.main(args) == 0 and (out / "final.musicxml").exists()
            assert cli.main(args) == 1 and model.call_count == 1  # no overwrite
        print("Offline checks passed.")


if __name__ == "__main__":
    smoke(Path(sys.argv[1]), Path(sys.argv[2]))
