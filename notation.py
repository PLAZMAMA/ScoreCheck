"""Vector evidence and provisional piano events. Coordinates are PDF points from top left."""

from collections import Counter, defaultdict
from itertools import groupby, pairwise

import pdfplumber
from PIL import Image, ImageChops

names = {
    0xE050: "Gclef",
    0xE062: "Fclef",
    0xE05C: "Cclef",
    0xE0A2: "whole",
    0xE0A3: "half",
    0xE0A4: "black",
    0xE240: "flag8up",
    0xE241: "flag8down",
    0xE242: "flag16up",
    0xE243: "flag16down",
    0xE260: "flat",
    0xE261: "natural",
    0xE262: "sharp",
    0xE263: "doubleSharp",
    0xE264: "doubleFlat",
    0xE1E7: "dot",
    0xE4A0: "accent",
    0xE4A1: "accent",
    0xE4A2: "staccato",
    0xE4A3: "staccato",
    0xE4A4: "tenuto",
    0xE4A5: "tenuto",
    0xE4AC: "marcato",
    0xE4AD: "marcato",
}
for start, seq in [
    (0xE080, [f"time{n}" for n in range(10)] + ["common", "cut"]),
    (0xE4E3, ["rest1", "rest2", "rest4", "rest8", "rest16", "rest32", "rest64"]),
    (
        0xE520,
        [
            "p",
            "m",
            "f",
            "r",
            "s",
            "z",
            "n",
            "pppppp",
            "ppppp",
            "pppp",
            "ppp",
            "pp",
            "mp",
            "mf",
            "pf",
            "ff",
            "fff",
            "ffff",
            "fffff",
            "ffffff",
        ],
    ),
]:
    names.update(enumerate(seq, start))
heads = {"whole", "half", "black"}


def extract(path):
    pages = []
    state = {"fifths": 0, "clefs": ["G", "F"], "bar": 0}
    with pdfplumber.open(path) as doc:
        for p in doc.pages:
            glyph = []
            for c in p.chars:
                s = c["text"]
                if len(s) == 1:
                    code = ord(s)
                    s = names.get(
                        code, f"U+{code:X}" if 0xE000 <= code <= 0xF8FF else s
                    )
                glyph.append(
                    [
                        s,
                        round(c["x0"], 2),
                        round(p.height - c["matrix"][5], 2),
                        round(c["width"], 2),
                    ]
                )
            geo = []
            for obj in p.lines + p.rects + p.curves:
                row = [obj["object_type"][0]] + [
                    round(obj[k], 2) for k in ("x0", "top", "x1", "bottom")
                ]
                if row[0] == "c":
                    row.append(
                        [
                            round(n, 2)
                            for op in obj.get("path", [])
                            for xy in op[1:]
                            if isinstance(xy, tuple)
                            for n in xy
                        ]
                    )
                geo.append(row)
            pages.append(
                {
                    "size": [p.width, p.height],
                    "glyphs": sorted(glyph, key=lambda g: (g[2], g[1])),
                    "geometry": geo,
                    "systems": infer(glyph, geo, state),
                }
            )
            p.close()
    return pages


def infer(glyph, geo, state):
    # Find five equally spaced horizontal lines, including segmented staff lines.
    spans = defaultdict(list)
    vert = []
    beams = []
    for k, x, y, u, v, *_ in geo:
        if k == "l" and v - y < 0.12 and u - x > 24:
            spans[round(y, 1)].append((x, u))
        if k == "l" and u - x < 0.15 and v - y > 5:
            vert.append((x, y, v))
        if k in ("r", "c") and 1 < v - y < 12 and u - x > 6:
            beams.append((x, y, u, v))
    levels = sorted(y for y, a in spans.items() if sum(b - a for a, b in a) > 60)
    staffs = []
    while len(levels) >= 5:
        a = levels[:5]
        d = (a[4] - a[0]) / 4
        if 2 <= d <= 14 and all(abs(y - a[0] - i * d) < 0.24 for i, y in enumerate(a)):
            staffs.append(
                (
                    a[0],
                    d,
                    min(x for x, _ in spans[a[0]]),
                    max(x for _, x in spans[a[0]]),
                )
            )
            del levels[:5]
        else:
            levels.pop(0)
    if len(staffs) % 2:
        return []
    systems = []
    for i in range(0, len(staffs), 2):
        (top, d, left, right), (low, _, _, _) = staffs[i : i + 2]
        mid = (low + top + 4 * d) / 2
        cuts = [left]
        for x, y, v in sorted(vert):
            if (
                left < x < right - 1.5 * d
                and abs(y - top) < 0.4 * d
                and (
                    v >= low - 0.4 * d
                    or any(abs(x - r) < 0.2 * d for _, r in spans[top])
                )
                and x - cuts[-1] > 1.5 * d
            ):
                cuts.append(x)
        cuts.append(right)
        if len(cuts) == 2 and right - left > 45 * d:
            cuts = sorted(
                {left, right} | {x for x, _ in spans[top] if left + d < x < right - d}
            )
        lo = (staffs[i - 1][0] + 4 * d + top) / 2 if i else top - 9 * d
        hi = (
            (staffs[i + 2][0] + low + 4 * d) / 2
            if i + 2 < len(staffs)
            else low + 13 * d
        )
        marks = sorted(
            [g for g in glyph if lo <= g[2] < hi and left - d <= g[1] < right],
            key=lambda g: g[1],
        )
        first = min(
            (x for s, x, y, w in marks if s in heads or s.startswith(("rest", "time"))),
            default=left,
        )
        signature = [
            s
            for s, x, y, w in marks
            if x < first and y < mid and s in ("flat", "sharp")
        ]
        if signature and len(set(signature)) == 1 and len(signature) <= 7:
            state["fifths"] = len(signature) * (-1 if signature[0] == "flat" else 1)
        sys = {
            "staffTops": [top, low],
            "space": round(d, 3),
            "bars": cuts,
            "fifthsHint": state["fifths"],
            "events": [],
        }
        systems.append(sys)
        for a, b in pairwise(cuts):
            state["bar"] += 1
            active = {}
            symbols = [g for g in marks if a <= g[1] < b]
            groups = [(x, list(g)) for x, g in groupby(symbols, key=lambda g: g[1])]
            for x, grp in groups:
                chords = defaultdict(list)
                for s, _, y, w in grp:
                    staff = int(y >= mid)
                    if s in ("Gclef", "Fclef", "Cclef"):
                        state["clefs"][staff] = s[0]
                    if (
                        s in ("flat", "sharp", "natural", "doubleSharp", "doubleFlat")
                        and x >= first
                    ):
                        active[staff, round((y - (top, low)[staff]) * 2 / d)] = {
                            "flat": -1,
                            "sharp": 1,
                            "natural": 0,
                            "doubleSharp": 2,
                            "doubleFlat": -2,
                        }[s]
                    if s.startswith("rest"):
                        sys["events"].append([state["bar"], staff + 1, x, s])
                    if s not in heads:
                        continue
                    if s == "whole" and abs(y - mid) < 1.5 * d:
                        nearby = [
                            j
                            for f, _, j, _ in grp
                            if f == "whole" and abs(j - y) < 3 * d
                        ]
                        staff = int(sum(nearby) / len(nearby) >= mid)
                        if any(f == "rest1" and j < mid for f, h, j, k in symbols):
                            staff = 1
                    stems = [
                        (xx, t, z)
                        for xx, t, z in vert
                        if min(abs(xx - x), abs(xx - x - w)) < 0.18 * d
                        and t - 0.35 * d <= y <= z + 0.35 * d
                        and z - t > 1.6 * d
                    ]
                    stem = min(
                        stems, key=lambda r: abs((r[1] + r[2]) / 2 - y), default=None
                    )
                    if stem:
                        staff = int((stem[1] + stem[2]) / 2 > mid)
                    direction = ""
                    duration = s
                    if stem:
                        xx, t, z = stem
                        direction = "up" if xx > x + w / 2 else "down"
                        tip = t if direction == "up" else z
                        flag = next(
                            (
                                f
                                for f, h, j, _ in symbols
                                if f.startswith("flag")
                                and abs(h - xx) < 0.3 * d
                                and abs(j - tip) < d
                            ),
                            None,
                        )
                        levels = sum(
                            l - 0.14 * d <= xx <= r + 0.14 * d
                            and y0 - 0.32 * d < tip < y1 + 0.32 * d
                            for l, y0, r, y1 in beams
                        )
                        if s == "black":
                            duration = (
                                "16th"
                                if flag and "16" in flag or levels >= 2
                                else "eighth"
                                if flag or levels
                                else "quarter"
                            )
                    pos = round((y - (top, low)[staff]) * 2 / d)
                    base = {"G": 38, "F": 26, "C": 32}[state["clefs"][staff]]
                    idx = base - pos
                    step = "CDEFGAB"[idx % 7]
                    fifths = state["fifths"]
                    alter = active.get(
                        (staff, pos),
                        (-1 if step in "BEADGCF"[:-fifths] else 0)
                        if fifths < 0
                        else int(step in "FCGDAEB"[:fifths]),
                    )
                    pitch = (
                        step
                        + ("b" * -alter if alter < 0 else "#" * alter)
                        + str(idx // 7)
                    )
                    dotted = any(
                        f == "dot" and 0 < h - x - w < d and abs(j - y) < 0.8 * d
                        for f, h, j, _ in symbols
                    )
                    chords[staff, duration + ("." if dotted else ""), direction].append(
                        (idx, pitch)
                    )
                for (staff, dur, stem), pitches in chords.items():
                    sys["events"].append(
                        [
                            state["bar"],
                            staff + 1,
                            x,
                            dur,
                            stem,
                            "+".join(p for _, p in sorted(pitches)),
                        ]
                    )
        # A simultaneous whole and a shorter line commonly indicate separate voices.
        for e in sys["events"]:
            base = 1 if e[1] == 1 else 5
            others = [n for n in sys["events"] if n[:2] == e[:2] and len(n) > 4]
            extra = e[3] == "whole" and any(n[3] != "whole" for n in others)
            if len(e) > 4:
                e.append(base + int(extra))
        sys["markings"] = [
            [f, x, y]
            for f, x, y, w in marks
            if f in set(names.values()) - heads and not f.startswith(("flag", "rest"))
        ]
    return systems


def counts(page):
    return Counter(s for s, *_ in page["glyphs"])


def compare(src, dst, images, rendered, folder):
    """Summarize geometric displacement, symbol counts, and page ink differences."""
    result = []
    for i in range(max(len(src), len(dst))):
        item = {"page": i + 1}
        result.append(item)
        if i >= min(len(src), len(dst)):
            item["issue"] = (
                "extra render page" if i >= len(src) else "missing render page"
            )
            continue
        a, b = src[i], dst[i]
        if all(any(system.get("events") for system in page["systems"]) for page in (a, b)):
            compare_vectors(a, b, item)
        else:
            item.update(symbolComparison="unavailable", reason="No paired vector events on one or both pages")
        with Image.open(images[i]) as im, Image.open(rendered[i]) as out:
            x = im.convert("L")
            y = out.convert("L").resize(x.size)
            # Shared ink is dark, missing ink red, added ink blue.
            Image.merge("RGB", (y, ImageChops.darker(x, y), x)).save(
                folder / f"diff-{i + 1:03}.png"
            )
            item["changedPixelPercent"] = round(
                100
                * sum(ImageChops.difference(x, y).histogram()[41:])
                / (x.width * x.height),
                3,
            )
    return result


def compare_vectors(a, b, item):
    item["missing"] = dict(counts(a) - counts(b))
    item["extra"] = dict(counts(b) - counts(a))

    def group(pg):
        groups = defaultdict(list)
        for s in pg["systems"]:
            for e in s["events"]:
                groups[tuple(e[:2])].append("/".join(map(str, e[3:])))
        return groups

    g, h = group(a), group(b)
    item["eventDifferences"] = [
        {"bar": k[0], "staff": k[1], "source": g.get(k), "render": h.get(k)}
        for k in sorted(g.keys() | h.keys())
        if g.get(k) != h.get(k)
    ]
    # Match same symbols by nearest baseline in page-normalized coordinates.
    pool = defaultdict(list)
    for s, x, y, _ in b["glyphs"]:
        pool[s].append(
            (x * a["size"][0] / b["size"][0], y * a["size"][1] / b["size"][1])
        )
    moved = []
    for s, x, y, _ in a["glyphs"]:
        if not pool[s]:
            continue

        def dist(xy, x=x, y=y):
            return max(abs(xy[0] - x), abs(xy[1] - y))

        pt = min(pool[s], key=dist)
        pool[s].remove(pt)
        if dist(pt) > 1:
            moved.append([s, x, y, round(pt[0], 1), round(pt[1], 1)])
    item.update(movedCount=len(moved), movedExamples=moved[:30])
    item["pathComparison"] = geometry_difference(a["geometry"], b["geometry"])
    item["geometryCounts"] = [
        dict(Counter(row[0] for row in pg["geometry"])) for pg in (a, b)
    ]


def geometry_difference(a, b):
    """Match nearby paths by shape and position, including tie control points."""
    from math import floor

    buckets = defaultdict(set)

    def key(row):
        return (row[0], floor(row[1] / 10), floor(row[2] / 10))

    def coords(row):
        return row[1:5] + (row[5] if len(row) > 5 else [])

    for j, r in enumerate(b):
        buckets[key(r)].add(j)
    missing = changed = matches = 0
    examples = []
    for row in a:
        k, x, y = key(row)
        u = coords(row)
        candidates = [
            i
            for h in range(x - 1, x + 2)
            for v in range(y - 1, y + 2)
            for i in buckets.get((k, h, v), ())
        ]

        def error(j, u=u):
            t = coords(b[j])
            return (
                max(abs(r - s) for r, s in zip(u, t))
                if len(t) == len(u)
                else float("inf")
            )

        i = min(candidates, key=error, default=None)
        if i is None or error(i) > 10:
            missing += 1
            continue
        buckets[key(b[i])].remove(i)
        matches += 1
        if error(i) > 0.25:
            changed += 1
            if len(examples) < 12:
                examples.append([row[:5], b[i][:5], round(error(i), 2)])
    return {
        "unmatchedSource": missing,
        "unmatchedRender": len(b) - matches,
        "changed": changed,
        "examples": examples,
    }
