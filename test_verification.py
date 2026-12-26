"""Offline tests for independent readings, repair safeguards and resumable runs."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from lxml import etree as ET
from PIL import Image

import benchmark_summary
import pipeline
import verification
from generation import generate, trace_context
from providers import ProviderError
from score_events import analyze, differences, parse_page
from stages import StageLog, conversion_phases
from test_scan_review import example


def displaced():
    return example().replace('<rest measure="yes"/>',
                             '<rest measure="yes"><display-step>C</display-step>'
                             '<display-octave>5</display-octave></rest>', 1)


class EventTests(unittest.TestCase):
    def test_cross_staff_and_short_voice(self):
        raw = example().replace('<note><rest measure="yes"/><duration>3</duration><voice>1</voice>'
                                '<staff>1</staff></note>', '''
        <note><pitch><step>B</step><octave>4</octave></pitch><duration>1</duration>
          <voice>1</voice><type>quarter</type><staff>1</staff></note>
        <note><chord/><pitch><step>D</step><octave>5</octave></pitch><duration>1</duration>
          <voice>1</voice><type>quarter</type><staff>1</staff></note>
        <note><rest/><duration>2</duration><voice>1</voice><type>half</type><staff>2</staff></note>
        ''', 1)
        bars, issues = analyze(raw)
        self.assertEqual(issues, [])
        self.assertEqual([e[2] for e in bars[0]], ["0", "0", "1", "0"])
        short = raw.replace('<duration>3</duration><voice>2', '<duration>2</duration><voice>2', 1)
        self.assertIn(["P1", "1", "voice 2: ends at 2, meter implies 3"], pipeline.timing(short))
        forward = short.replace('</measure>', '<forward><duration>1</duration><voice>2</voice></forward></measure>', 1)
        self.assertEqual(pipeline.timing(forward), [])
        overlap = raw.replace('<voice>2</voice>', '<voice>1</voice>', 1)
        self.assertTrue(any('overlap' in line[-1] for line in pipeline.timing(overlap)))

    def test_alter_tuplets_ties_and_display(self):
        raw = example().replace("<divisions>1", "<divisions>3").replace("<duration>3", "<duration>9")
        raw = raw.replace('<rest measure="yes"/><duration>9</duration><voice>1</voice>', '''
        <pitch><step>G</step><alter>1</alter><octave>4</octave></pitch>
        <duration>1</duration><tie type="start"/><voice>1</voice><type>eighth</type>
        <time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>''', 1)
        bars, warnings = analyze(raw)
        self.assertEqual(bars[0][0][3:6], ["1/3", "G#4", "eighth"])
        self.assertTrue(any('unmatched tie' in i["message"] for i in warnings))
        self.assertFalse(any('written length' in i["message"] for i in warnings))
        self.assertTrue(any('far from staff' in i[-1] for i in pipeline.timing(
            displaced().replace("5</display-octave>", "0</display-octave>"))))

    def test_events_validate_and_compare(self):
        bars, _ = analyze(displaced())
        page = parse_page({"systems": [bars]})
        self.assertEqual(page["systems"][0][0][0][6]["display"], "C5")
        bars[0][0][2] = "1/0"
        with self.assertRaises(ValueError):
            parse_page(page)
        for invalid in [{}, {"systems": []}, {"systems": [[[]]]}, {"systems": [1]}]:
            with self.assertRaises(ValueError):
                parse_page(invalid)
        a = [[1, "1", "0", "1", "D5", "quarter", {"stem": "up"}]]
        b = [[1, "5", "0", "1", "D5", "quarter", {"stem": "up"}]]
        self.assertEqual(differences(a, b), [])
        b[0][6]["stem"] = "down"
        self.assertEqual(differences(a, b), ["stem"])

    def test_edit_scope_and_structure(self):
        raw = example()
        bar = ET.fromstring(raw.encode()).find("part/measure")
        text = ET.tostring(bar, encoding="unicode")
        for edits in ([[2, 1, {"display": "G4"}]], [[1, 0, {"display": None}]],
                      [[1, "<!DOCTYPE a><measure/>"]], [[1, text.replace("3</beats>", "5</beats>")]],
                      [[1, text], [1, text]], [[1, 1, {"display": "C5"}], [1, text]]):
            with self.assertRaises(ValueError):
                verification.apply_edits(raw, edits, {1})
        modified = verification.apply_edits(raw, [[1, text.replace(
            '<duration>3</duration><voice>2', '<duration>2</duration><voice>2')]], {1})
        with self.assertRaisesRegex(ValueError, "warning"):
            verification.guard(raw, modified, [{"events": analyze(raw)[0][0]}], {1})


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.page = self.root / "original.png"
        Image.new("L", (40, 60), 255).save(self.page)
        self.data = [{"systems": [], "geometry": [], "glyphs": [], "size": [40, 60]}]
        self.source = ([self.page], self.data)
        self.client = Mock(verify_scan=True, provider="mock", model="vision#xhigh",
                           limit=2048, tools=True, resume_from=None)
        self.reading = json.dumps({"systems": [analyze(displaced())[0]]})

    def run_model(self, name, replies, fail_export=False):
        client = self.client
        client.generate.reset_mock()
        client.generate.side_effect = replies
        out = self.root / name
        out.mkdir()
        log = StageLog(out, conversion_phases(client), lambda _: None)

        def export(_, flag, path, xml):
            if fail_export and path.parent.name == "review":
                raise RuntimeError("export failed")
            path.touch()

        def render(pdf, folder, *_):
            page = folder / "page-1.png"
            page.write_bytes(self.page.read_bytes())
            (folder / "info.txt").touch()
            pipeline.save(folder / "evidence.json", self.data)
            return [page], self.data

        with (patch("pipeline.executable"), patch("pipeline.command", side_effect=export),
              patch("pipeline.pages", side_effect=render), patch("pipeline.homr", return_value=example())):
            results = list(pipeline.run_passes(out, self.source, client, log=log, status=lambda _: None))
        log.finish()
        self.assertEqual([r[0] for r in results], ["Draft", "Corrected"])
        return results[-1][1]

    def test_verified_repair_and_resume(self):
        reply = '[[1,1,{"display":"C5"}]]'
        result = self.run_model("one", [self.reading, example(), reply])
        read, correction, review = self.client.generate.call_args_list
        self.assertNotIn("<score-partwise", read.args[0])
        self.assertEqual(read.args[1], [self.page])
        self.assertFalse((read.kwargs["work"] / "draft.musicxml").exists())
        self.assertTrue((correction.kwargs["work"] / "draft.musicxml").exists())
        self.assertIn("Independent source reading", correction.args[0])
        rows = json.loads(review.args[0].split("Image indices start at 1.\n")[1])
        self.assertEqual([row["ordinal"] for row in rows], [1])
        self.assertEqual(result["review"]["status"], "applied")
        self.assertFalse(result["review"]["after"]["targets"])
        self.assertTrue(all(p.exists() for p in result["pages"] + result["diff"]))
        self.assertNotIn("display-step", (self.root / "one/before-review/score.musicxml").read_text())
        self.assertIn("display-step", (self.root / "one/corrected/score.musicxml").read_text())
        self.client.resume_from = self.root / "one/corrected"
        resumed = self.run_model("two", ["[]"])
        self.assertEqual(self.client.generate.call_count, 1)
        self.assertEqual(resumed["review"]["status"], "unchanged")
        self.assertNotIn("display-step", resumed["xml"])
        self.client.model = "vision#high"
        self.run_model("three", [self.reading, example(), reply])
        self.assertEqual(self.client.generate.call_count, 3)

    def test_failed_repairs_leave_candidate_intact(self):
        for i, reply in enumerate(["invalid", '[[2,1,{"display":"C5"}]]',
                                   RuntimeError("sensitive"), '[[1,1,{"display":"C5"}]]']):
            result = self.run_model(str(i), [self.reading, example(), reply], fail_export=i == 3)
            self.assertEqual(result["review"]["status"], "kept_candidate")
            self.assertNotIn("sensitive", json.dumps(result["review"]))
            self.assertNotIn("display-step", (self.root / str(i) / "corrected/score.musicxml").read_text())

    def test_agreed_coverage_and_section_inputs(self):
        root = ET.fromstring(example().encode())
        part = root.find("part")
        part.remove(part[-1])
        result = self.run_model("retry", [self.reading, ET.tostring(root, encoding="unicode"),
                                          displaced()])
        self.assertEqual(result["review"]["status"], "no_flags")
        retry = self.client.generate.call_args_list[-1]
        self.assertIn("agree on 3 measures", retry.args[0])
        with patch("sections.MAX_BYTES", 1):
            replies = [self.reading]
            for m in ET.fromstring(displaced().encode()).findall("part/measure"):
                section = ET.fromstring(displaced().encode())
                section.find("part")[:] = [m]
                replies.append(ET.tostring(section, encoding="unicode"))
            result = self.run_model("split", replies)
        self.assertEqual(result["review"]["status"], "no_flags")
        for call in self.client.generate.call_args_list[1:]:
            records = json.loads((call.kwargs["work"] / "reading.json").read_text())
            self.assertEqual(len(records), 1)

    def test_paired_summary(self):
        good = {key: {"rate": 0} for key in benchmark_summary.CATEGORIES}
        good.update(perfect_measures=3, measures=3)
        bad = {key: {"rate": 1} for key in benchmark_summary.CATEGORIES}
        bad.update(perfect_measures=0, measures=4, failed="missing")
        lines = list(benchmark_summary.summary({"a/1": good, "a/2": bad, "b/1": good, "b/2": good}))
        self.assertIn("50.000%", lines[1])
        self.assertIn("3/3 perfect", lines[2])
        self.assertEqual(lines[3], lines[7])

    def test_uncertain_alignment_and_clean_skip(self):
        result = self.run_model("same", ["{}", self.reading, displaced()])
        self.assertEqual(result["review"]["status"], "no_flags")
        short = json.loads(self.reading)
        short["systems"][0].pop()
        result = self.run_model("short", [json.dumps(short), example()])
        self.assertEqual(result["review"]["status"], "unaligned")
        self.assertEqual(result["review"]["counts"], {"read": 2, "xml": 3})

    @patch("generation.sleep")
    def test_retry_requires_short_explicit_retry_signal(self, sleep):
        def call(name, replies):
            self.client.generate.reset_mock()
            self.client.generate.side_effect = replies
            return generate(self.client, "abc", [self.page], trace_context(self.client, [self.page]),
                            self.root, name, "Correction", "Correct with model", None, lambda _: None)
        error = ProviderError("busy, sensitive", 503, 2, "req-1")
        self.assertEqual(call("busy", [error, "success"]), "success")
        sleep.assert_called_once_with(2)
        trace = (self.root / "generation-busy.json").read_text()
        self.assertNotIn("sensitive", trace)
        self.assertEqual(json.loads(trace)["request_id"], "req-1")
        with self.assertRaises(ProviderError):
            call("twice", [error, error, "third"])
        self.assertEqual(self.client.generate.call_count, 2)
        for i, error in enumerate([TimeoutError(), ProviderError("quota", 429, 2),
                                   ProviderError("busy", 503, 90), ProviderError("denied", 403, 1)]):
            with self.assertRaises(type(error)):
                call(str(i), [error, "no"])
            self.assertEqual(self.client.generate.call_count, 1)


if __name__ == "__main__":
    unittest.main()
