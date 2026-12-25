"""Offline checks for correcting a long score in sections. No provider or PDF needed."""

import unittest
from unittest.mock import patch

from lxml import etree as ET

import sections


def clef(staff, sign):
    return f'<clef number="{staff}"><sign>{sign}</sign><line>2</line></clef>'


def score(count):
    """Pages start at 5 and 9, a system at 3. Staff 2 changes to a G clef inside measure 2."""
    note = "<note><rest/><duration>4</duration></note>"
    body = ""
    for n in range(1, count + 1):
        body += f'<measure number="{n}">'
        if n == 1:
            body += (
                "<attributes><divisions>4</divisions><key><fifths>4</fifths></key>"
                "<time><beats>1</beats><beat-type>4</beat-type></time><staves>2</staves>"
                + clef(1, "G") + clef(2, "F") + "</attributes>"
            )
        if n == 3:
            body += '<print new-system="yes"/>'
        if n in (5, 9):
            body += f"<attributes><staves>2</staves>{clef(1, 'G')}</attributes>"
        body += note
        if n == 2:
            body += f"<attributes>{clef(2, 'G')}</attributes>"
        body += "</measure>"
    return ET.fromstring(
        '<score-partwise version="4.0"><part-list/><part id="P1">' + body + "</part></score-partwise>"
    )


def numbers(measures):
    return [int(m.get("number")) for m in measures]


class SectionTests(unittest.TestCase):
    def split(self, root, limit):
        with patch("sections.MAX_BYTES", limit):
            return sections.split(root.findall("part/measure"))

    def test_split(self):
        root = score(12)
        whole = sections.size(root.findall("part/measure"))
        self.assertEqual(len(self.split(root, whole)), 1)
        pages = self.split(root, whole // 2)
        self.assertEqual([numbers(p)[0] for p in pages], [1, 5, 9])
        self.assertEqual(sum(map(numbers, pages), []), list(range(1, 13)))
        # A page that is still too long is cut at its system, then at a barline.
        tiny = self.split(root, 1)
        self.assertEqual([len(p) for p in tiny], [1] * 12)
        first_page = root.findall("part/measure")[:4]
        with patch("sections.MAX_BYTES", sections.size(first_page) - 1):
            self.assertEqual([numbers(p)[0] for p in sections.split(first_page)], [1, 3])

    def test_round_trip(self):
        root = score(12)
        parts = [sections.standalone(root, p) for p in self.split(root, 900)]
        self.assertGreater(len(parts), 1)
        opening = ET.fromstring(parts[1].encode()).find("part/measure/attributes")
        self.assertEqual([c.tag for c in opening], ["divisions", "key", "time", "staves", "clef", "clef"])
        self.assertEqual(opening.findtext("clef[@number='2']/sign"), "G")
        joined = ET.fromstring(sections.join(parts).encode())
        self.assertEqual(numbers(joined.findall("part/measure")), list(range(1, 13)))
        self.assertEqual(len(joined.findall(".//key")), 1)
        self.assertEqual(len(joined.findall(".//note")), 12)

    def test_added_measure_moves_later_numbers(self):
        root = score(12)
        one, two = (sections.standalone(root, m) for m in (
            root.findall("part/measure")[:4], root.findall("part/measure")[4:]))
        one = one.replace("</part>", '<measure number="5"/></part>')
        joined = ET.fromstring(sections.join([one, two]).encode())
        self.assertEqual(numbers(joined.findall("part/measure")), list(range(1, 14)))

    def test_check_tags(self):
        note = "<note><rest/><duration>4</duration><voice>1</voice><staff>1</staff></note>"
        xml = f"<score-partwise><part><measure><attributes><staves>2</staves></attributes>{note}</measure></part></score-partwise>"
        sections.check_tags(xml)
        sections.check_tags(xml.replace("<staves>2</staves>", "").replace("<staff>1</staff>", ""))
        for tag in ("<voice>1</voice>", "<staff>1</staff>"):
            with self.assertRaises(ValueError):
                sections.check_tags(xml.replace(tag, ""))

    def test_check(self):
        root = score(12)
        measures = root.findall("part/measure")[4:8]
        sections.check(sections.standalone(root, measures), measures, False)
        for wrong in (root.findall("part/measure"), root.findall("part/measure")[3:8], measures[:1]):
            with self.assertRaises(ValueError):
                sections.check(sections.standalone(root, wrong), measures, False)


if __name__ == "__main__":
    unittest.main()
