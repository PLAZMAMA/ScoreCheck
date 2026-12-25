"""Deterministic elapsed-time checks. No provider or PDF needed."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stages import StageLog, duration


class StageTests(unittest.TestCase):
    def test_elapsed(self):
        events = []
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch(
                "stages.perf_counter", side_effect=[1, 1.25, 801, 864, 900, 900.5]
            ):
                source = StageLog(root, ["Source"], events.append)
                with source.stage("Source", "Inspect PDF"):
                    self.assertEqual(events[-1][0][0]["state"], "Running")
                source.finish()
                run = StageLog(
                    root, ["Draft", "Correction"], events.append, source.rows
                )
                with run.stage("Draft", "Transcribe with homr"):
                    pass
                with (
                    self.assertRaises(ValueError),
                    run.stage("Draft", "Validate MusicXML"),
                ):
                    raise ValueError("bad XML")
                run.finish()
            report = json.loads((root / "timings.json").read_text())
            self.assertEqual(report["total_seconds"], 63.75)
            self.assertEqual(report["run_seconds"], 63.5)
            self.assertEqual(report["stages"][5]["state"], "Failed")
            self.assertEqual(report["stages"][6]["state"], "Skipped")
            self.assertIsNone(report["stages"][6]["seconds"])
            self.assertEqual(duration(63.5), "1:03.5")


if __name__ == "__main__":
    unittest.main()
