"""Split a long draft between measures for correction, then join the corrected sections."""

import copy

from lxml import etree as ET

# shortcut: one size for every model. gpt-6.2-sol refused a 206 KB score and returned
# 116 KB ones. Make it a setting if a model with a smaller output limit is used.
MAX_BYTES = 120_000
# What a section must restate to stand alone, in schema order.
STATE = ("divisions", "key", "time", "staves", "part-symbol", "clef")


def size(measures):
    return sum(len(ET.tostring(m)) for m in measures)


def starts_page(measure):
    # homr writes no new-page; it restates the staves at the top of each page instead.
    return bool(measure.xpath("print[@new-page='yes'] | attributes/staves"))


def starts_system(measure):
    return bool(measure.xpath("print[@new-system='yes']"))


def split(measures):
    """Lists of whole measures, cut at page starts, else system starts, else any barline."""
    if size(measures) <= MAX_BYTES or len(measures) < 2:
        return [measures]
    for starts in (starts_page, starts_system, lambda _: True):
        cuts = [i for i in range(1, len(measures)) if starts(measures[i])]
        if cuts:
            break
    cut = min(cuts, key=lambda i: abs(size(measures[:i]) - size(measures[i:])))
    return split(measures[:cut]) + split(measures[cut:])


def read(state, attributes):
    for item in (child for a in attributes for child in a if child.tag in STATE):
        staff = item.get("number") or ("1" if item.tag == "clef" else "")
        state[item.tag, staff] = item


def leading(measure):
    """The attributes elements before the measure's first note."""
    found = []
    for item in measure:
        if item.tag in ("note", "backup", "forward"):
            break
        if item.tag == "attributes":
            found.append(item)
    return found


def restate(measure, state):
    """Make `state` the measure's opening signatures and clefs."""
    for attributes in leading(measure):
        for item in [c for c in attributes if c.tag in STATE]:
            attributes.remove(item)
        if not len(attributes):
            measure.remove(attributes)
    if state:
        opening = ET.Element("attributes")
        for key in sorted(state, key=lambda k: (STATE.index(k[0]), k[1])):
            opening.append(copy.deepcopy(state[key]))
        measure.insert(0, opening)


def standalone(root, measures):
    """A score holding only `measures`, opening with the signatures and clefs in force."""
    state = {}
    for measure in root.findall("part/measure"):
        if measure is measures[0]:
            break
        read(state, measure.findall("attributes"))
    read(state, leading(measures[0]))
    score = copy.deepcopy(root)
    part = score.find("part")
    part[:] = [copy.deepcopy(m) for m in measures]
    restate(part[0], state)
    return ET.tostring(score, encoding="unicode")


def check_tags(xml):
    """Reject a two-staff correction with untagged notes. The schema allows it, but the hands get mixed up."""
    root = ET.fromstring(xml.encode())
    if not root.xpath("//staves[. > 1]"):
        return
    for tag in ("voice", "staff"):
        missing = root.xpath(f"count(//note[not({tag})])")
        if missing:
            raise ValueError(
                f"{missing:.0f} notes have no <{tag}>. Every note in a two-staff part needs <voice> and <staff>."
            )


def check(xml, measures, first):
    """Reject a reply that is not the requested section, so joining cannot repeat or lose music."""
    root = ET.fromstring(xml.encode())
    got = root.findall("part/measure")
    start, end = measures[0].get("number"), measures[-1].get("number")
    if len(root.findall("part")) != 1:
        raise ValueError("Expected exactly one part.")
    if not first and got[0].get("number") != start:
        raise ValueError(f"The first measure must be number {start}.")
    # shortcut: homr can miscount measures, so allow some slack. A small real loss passes.
    if abs(len(got) - len(measures)) > max(2, len(measures) // 4):
        raise ValueError(
            f"Expected measures {start} to {end} only, but got {len(got)} measures."
        )


def text(item):
    return item is not None and [(e.tag, (e.text or "").strip()) for e in item.iter()]


def join(documents):
    """One score from the corrected sections, without the signatures and clefs they restate."""
    score = ET.fromstring(documents[0].encode())
    part = score.find("part")
    for document in documents[1:]:
        measures = ET.fromstring(document.encode()).findall("part/measure")
        state, opening = {}, {}
        for measure in part:
            read(state, measure.findall("attributes"))
        read(opening, leading(measures[0]))
        restate(
            measures[0],
            {k: v for k, v in opening.items() if text(v) != text(state.get(k))},
        )
        # A correction may add or drop a measure, which moves every later number.
        numbers = [int(m.get("number")) for m in part if m.get("number").isdigit()]
        shift = numbers[-1] + 1 - int(measures[0].get("number"))
        for measure in measures:
            if measure.get("number").isdigit():
                measure.set("number", str(int(measure.get("number")) + shift))
        part.extend(measures)
    return ET.tostring(score, encoding="unicode")
