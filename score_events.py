"""Compact printed events and per-voice MusicXML checks, in rational quarter notes."""

from collections import Counter, defaultdict
from fractions import Fraction
import re

from lxml import etree as ET

LENGTHS = {name: Fraction(32, 2**i) for i, name in enumerate(
    "maxima long breve whole half quarter eighth 16th 32nd 64th 128th 256th 512th 1024th".split()
)}
FIELDS = """Each event is [staff,voice,onset,duration,pitch,type,options]. Staff is 1 or 2.
Use consistent voice IDs, normally 1 and 2 above, 5 and 6 below. Follow a voice across staves.
Onset from bar start and sounding duration are quarter-note fractions as strings ("0","1/3","3/2").
Grace duration is "0". Pitch includes active alterations (C#4, Bbb3) or r for rest.
Type is the MusicXML written type (quarter, eighth, 16th etc.) or measure for full-bar rests.
Options is an object. Omit unknowns. Use stem (up/down), display (rest position like C4),
dots (count), chord (true on subsequent heads), acc (printed accidental name), beams (array by
level), ties and slurs (arrays of start/stop), uncertain (true), xy (center in source pixels).
Separate simultaneous notes of different lengths or stems into independent voices."""


def rational(value):
    if type(value) not in (int, str) or not re.fullmatch(r"\d{1,6}(/[1-9]\d{0,5})?", str(value)):
        raise ValueError("Expected a nonnegative fraction in quarter notes.")
    return str(Fraction(value))


def parse_page(data):
    """Validate a source-only reading. Each system contains bars, each bar contains events."""
    if not isinstance(data, dict) or not isinstance(data.get("systems"), list):
        raise ValueError("Expected an object with a systems array.")
    state = data.get("state", "")
    if not isinstance(state, str) or len(state) > 512:
        raise ValueError("Expected a short end-of-page state.")
    count = 0
    for system in data["systems"]:
        if not isinstance(system, list) or not system:
            raise ValueError("Each system must contain at least one measure.")
        for bar in system:
            if not isinstance(bar, list):
                raise ValueError("Each measure must be an event array.")
            for event in bar:
                if not isinstance(event, list) or len(event) != 7:
                    raise ValueError("Each event must have seven fields.")
                staff, voice, onset, length, pitch, kind, opts = event
                if (type(staff) != int or staff not in (1, 2)
                        or type(voice) not in (int, str) or not re.fullmatch(r"[\w.-]{1,16}", str(voice))
                        or not isinstance(pitch, str) or not re.fullmatch(r"r|[A-G](##?|bb?)?[0-9]", pitch)
                        or not isinstance(kind, str) or kind not in (*LENGTHS, "measure")
                        or not isinstance(opts, dict)):
                    raise ValueError("Invalid staff, voice, pitch, written type or options.")
                for key, value in opts.items():
                    valid = (
                        (key == "stem" and value in ("up", "down", "none", "double"))
                        or (key == "display" and isinstance(value, str) and re.fullmatch("[A-G][0-9]", value))
                        or (key == "dots" and type(value) == int and 0 <= value <= 8)
                        or (key in ("chord", "uncertain") and type(value) == bool)
                        or (key == "acc" and isinstance(value, str) and len(value) <= 40)
                        or (key in ("beams", "ties", "slurs") and isinstance(value, list)
                            and len(value) <= 16 and all(isinstance(x, str) and len(x) <= 20 for x in value))
                        or (key == "xy" and isinstance(value, list) and len(value) == 2
                            and all(type(x) in (int, float) and 0 <= x <= 4000 for x in value))
                    )
                    if not valid:
                        raise ValueError("Invalid event option.")
                event[1:4] = [str(voice), rational(onset), rational(length)]
                count += 1
    if not count:
        raise ValueError("Missing all events on this page.")
    return {"systems": data["systems"], "state": state}


def meter(time):
    beats = time.findall("beats")
    if not beats:
        return None
    return sum(Fraction(4 * sum(map(int, x.text.split("+"))), int(y.text))
               for x, y in zip(beats, time.findall("beat-type")))


def printed_event(note, onset, length, voice, staff):
    rest = note.find("rest")
    kind = note.findtext("type", "")
    opts = {}
    if rest is not None:
        pitch = "r"
        if rest.get("measure") == "yes":
            kind = "measure"
        if rest.find("display-step") is not None:
            opts["display"] = rest.findtext("display-step") + rest.findtext("display-octave", "")
    else:
        alter = Fraction(note.findtext("pitch/alter", "0"))
        accidental = {-2: "bb", -1: "b", 0: "", 1: "#", 2: "##"}.get(alter, f"({alter})")
        pitch = note.findtext("pitch/step", "?") + accidental + note.findtext("pitch/octave", "")
    if note.find("chord") is not None:
        opts["chord"] = True
    if note.findall("dot"):
        opts["dots"] = len(note.findall("dot"))
    for key, tag in (("stem", "stem"), ("acc", "accidental")):
        if note.findtext(tag):
            opts[key] = note.findtext(tag)
    if note.findall("beam"):
        opts["beams"] = [b.text for b in note.findall("beam")]
    for key, tag in (("ties", "tie"), ("slurs", "notations/slur")):
        if note.findall(tag):
            opts[key] = [t.get("type") for t in note.findall(tag)]
    return [staff, voice, str(onset), str(length), pitch, kind, opts]


def analyze(xml):
    """Track the part cursor and each logical voice separately, including explicit silence.

    Voice gaps and displaced rests are review hints. Partial voices and repeat endings
    can be intentional. Never modify the score based solely on these warnings.
    """
    bars, issues = [], []
    root = ET.fromstring(xml.encode(), ET.XMLParser(resolve_entities=False, no_network=True))
    for part in root.findall("part"):
        divisions, expected, clefs = Fraction(1), None, {}
        open_ties = defaultdict(list)
        for index, m in enumerate(part.findall("measure"), 1):
            events, spans = [], defaultdict(list)
            bars.append(events)
            cursor = end = Fraction(0)
            anchor = None
            implicit = m.get("implicit") == "yes"

            def warn(message, voice=""):
                issues.append(dict(part=part.get("id"), bar=index, number=m.get("number"),
                                   voice=voice, message=message))

            for item in m:
                if item.tag == "attributes":
                    divisions = Fraction(item.findtext("divisions", str(divisions)))
                    if item.find("time") is not None:
                        expected = meter(item.find("time"))
                    for clef in item.findall("clef"):
                        line = int(clef.findtext("line", "0"))
                        ref = {"G": 32, "F": 24, "C": 28}.get(clef.findtext("sign"))
                        staff = int(clef.get("number", "1"))
                        clefs[staff] = ref - 2 * (line - 1) if ref and line else None
                    continue
                if item.tag not in ("note", "backup", "forward"):
                    continue
                length = Fraction(item.findtext("duration", "0")) / divisions
                if item.tag == "backup":
                    cursor -= length
                    anchor = None
                    if cursor < 0:
                        warn("backup before measure start")
                    continue
                voice = item.findtext("voice", "1" if item.tag == "note" else "")
                staff = int(item.findtext("staff", "1"))
                if item.find("chord") is not None:
                    if not anchor or anchor[1] != voice:
                        warn("chord continuation without matching anchor", voice)
                        onset = cursor
                    else:
                        onset = anchor[0]
                        if length != anchor[2]:
                            warn("different durations at a shared chord onset", voice)
                else:
                    onset = cursor
                    anchor = (onset, voice, length) if item.tag == "note" else None
                    cursor += length
                    if voice and length:
                        spans[voice].append((onset, cursor))
                end = max(end, onset + length)
                if item.tag != "note":
                    continue
                event = printed_event(item, onset, length, voice, staff)
                if item.get("print-object") != "no":
                    events.append(event)
                pitch, kind, opts = event[4:]
                if kind in LENGTHS and length:
                    dots = opts.get("dots", 0)
                    written = LENGTHS[kind] * (2 - Fraction(1, 2**dots))
                    if item.find("time-modification") is not None:
                        written *= Fraction(int(item.findtext("time-modification/normal-notes")),
                                            int(item.findtext("time-modification/actual-notes")))
                    if written != length:
                        warn(f"{pitch} at {onset} written length {written}, duration {length}", voice)
                if "display" in opts and clefs.get(staff) is not None:
                    step = opts["display"]
                    height = int(step[1:]) * 7 + "CDEFGAB".index(step[0]) - clefs[staff]
                    if not -6 <= height <= 14:
                        warn(f"rest {step} at {onset} far from staff {staff}", voice)
                key = (voice, pitch)
                ties = opts.get("ties", [])
                drawn = [t.get("type") for t in item.findall("notations/tied")
                         if t.get("type") in ("start", "stop")]
                if sorted(ties) != sorted(drawn):
                    warn(f"{pitch} at {onset} sound and printed ties disagree", voice)
                if "stop" in ties:
                    if open_ties[key]:
                        open_ties[key].pop()
                    else:
                        warn(f"unmatched tie stop on {pitch}", voice)
                if "start" in ties:
                    open_ties[key].append((index, m.get("number")))
            if expected and not implicit and expected != end:
                warn(f"{end} quarter notes, meter implies {expected}")
            for voice, intervals in spans.items():
                until = Fraction(0)
                for start, stop in sorted(intervals):
                    if start < until:
                        warn(f"overlap at {start}", voice)
                    elif start > until:
                        warn(f"gap {until} to {start}", voice)
                    until = max(until, stop)
                if expected and not implicit and until != expected:
                    warn(f"ends at {until}, meter implies {expected}", voice)
        for (voice, pitch), starts in open_ties.items():
            for index, number in starts:
                issues.append(dict(part=part.get("id"), bar=index, number=number,
                                   voice=voice, message=f"unmatched tie start on {pitch}"))
    return bars, issues


def signature(e):
    return e[0], e[2], e[3], e[4], e[5]


def discrepancies(read, actual):
    """Count unmatched events in both directions, including duplications."""
    a = Counter(map(signature, read))
    b = Counter(map(signature, actual))
    return sum((a - b).values()) + sum((b - a).values())


def differences(read, actual):
    """Compare note multisets independent of XML serialization and voice naming."""
    reasons = set()
    if any(e[6].get("uncertain") for e in read):
        reasons.add("uncertain reading")
    for label, key in (("rest staff or duration", lambda e: signature(e) if e[4] == "r" else None),
                       ("pitch or staff", lambda e: (e[0], e[4]) if e[4] != "r" else None),
                       ("onset or written length", lambda e: (e[2], e[3], e[5], e[6].get("dots", 0)))):
        if Counter(filter(None, map(key, read))) != Counter(filter(None, map(key, actual))):
            reasons.add(label)
    if discrepancies(read, actual) and not reasons:
        reasons.add("pitch or rest at a different onset")
    remaining = list(actual)
    for e in read:
        other = next((x for x in remaining if signature(x) == signature(e)), None)
        if other is None:
            continue
        remaining.remove(other)
        for key in ("stem", "display", "acc", "beams", "ties", "slurs", "chord"):
            if key in e[6] and e[6][key] != other[6].get(key):
                reasons.add(key)
    # A single voice may cross staves. Ignore a consistent relabeling of voices.
    def streams(bar):
        groups = defaultdict(list)
        for e in bar:
            groups[e[1]].append(signature(e))
        return sorted(sorted(group) for group in groups.values())
    if streams(read) != streams(actual) and not reasons:
        reasons.add("voice grouping")
    return sorted(reasons)
