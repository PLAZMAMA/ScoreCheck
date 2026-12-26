"""Record processing time in the worker and publish independent UI snapshots."""

import json
from contextlib import contextmanager
from time import perf_counter

SOURCE = ("Inspect PDF", "Render original pages", "Extract notation")
VERIFY = (
    "Validate MusicXML",
    "Engrave with MuseScore",
    "Render score pages",
    "Extract rendered notation",
    "Compare with original",
    "Save report",
)
PLANS = {
    "Source": SOURCE,
    "Reading": ("Read original pages",),
    "Review": ("Inspect flagged bars", "Verify repairs"),
    "Draft": ("Transcribe with homr", "Transcribe with model", *VERIFY),
    "Correction": ("Correct with model", *VERIFY),
    "Local": ("Read MusicXML", *VERIFY),
}


def conversion_phases(client):
    if getattr(client, "verify_scan", False):
        return ["Reading", "Draft", "Correction", "Review"]
    return ["Draft", "Correction"] if client else ["Draft"]


def duration(seconds):
    if seconds < 1:
        return f"{seconds * 1000:.0f} ms" if seconds >= 0.001 else "<1 ms"
    if seconds < 59.995:
        return f"{seconds:.2f} s"
    minutes, tenths = divmod(round(seconds * 10), 600)
    return f"{minutes}:{tenths / 10:04.1f}"


class StageLog:
    def __init__(self, folder, phases, notify, source=()):
        self.path = folder / "timings.json"
        self.notify = notify
        self.rows = [dict(row) for row in source]
        self.rows.extend(
            {"phase": phase, "stage": stage, "state": "Pending", "seconds": None}
            for phase in phases
            for stage in PLANS[phase]
        )
        self.active = None
        self.publish()

    def publish(self):
        snapshot = [dict(row) for row in self.rows]
        self.notify((snapshot, self.active))
        source = sum(r["seconds"] or 0 for r in snapshot if r["phase"] == "Source")
        run = sum(r["seconds"] or 0 for r in snapshot if r["phase"] != "Source")
        data = {
            "source_seconds": round(source, 6),
            "run_seconds": round(run, 6),
            "total_seconds": round(source + run, 6),
            "stages": snapshot,
        }
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2), encoding="utf8")
        temp.replace(self.path)

    @contextmanager
    def stage(self, phase, name):
        row = next(r for r in self.rows if r["phase"] == phase and r["stage"] == name)
        row["attempt"] = row.get("attempt", 0) + 1
        row["state"] = "Running"
        self.active = perf_counter()
        self.notify(([dict(r) for r in self.rows], self.active))
        try:
            yield
        except BaseException:
            row["state"] = "Failed"
            raise
        else:
            row["state"] = "Done"
        finally:
            elapsed = round(perf_counter() - self.active, 6)
            row["attempts"] = [
                *row.get("attempts", []),
                {"seconds": elapsed, "state": row["state"]},
            ]
            row["seconds"] = round((row["seconds"] or 0) + elapsed, 6)
            self.active = None
            self.publish()

    def finish(self, phase=None):
        for row in self.rows:
            if row["state"] == "Pending" and (phase is None or row["phase"] == phase):
                row["state"] = (
                    "Blocked"
                    if row["phase"] == "Correction"
                    and not row.get("attempt")
                    and not any(
                        r["phase"] == "Correction" and r.get("attempt")
                        for r in self.rows
                    )
                    else "Skipped"
                )
        self.publish()
