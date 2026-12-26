"""No credentials or network. Use python3 -m unittest test_scan_review."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw

import pipeline
import scan_guide
from notation import compare


def example():
    attrs = ('<attributes><divisions>1</divisions><time><beats>3</beats><beat-type>4</beat-type></time>'
             '<staves>2</staves><clef number="1"><sign>G</sign><line>2</line></clef>'
             '<clef number="2"><sign>F</sign><line>4</line></clef></attributes>')
    def rest(staff):
        return (f'<note><rest measure="yes"/><duration>3</duration><voice>{staff}</voice>'
                f'<staff>{staff}</staff></note>')
    bars = ''.join(f'<measure number="{i}">{attrs}{rest(1)}<backup><duration>3</duration></backup>'
                   f'{rest(2)}</measure>' for i in range(1,4))
    return ('<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name>'
            '</score-part></part-list><part id="P1">'+bars+'</part></score-partwise>')


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.file = self.root/'source.png'
        Image.new('L',(123,200),255).save(self.file)
        self.blank = dict(size=[123,200], systems=[], geometry=[], glyphs=[])
        self.vector = dict(self.blank,systems=[{'events':[[1,1,0,'quarter']]}],glyphs=[['black',30,21,5]])

    def test_empty_extraction(self):
        for a,b,expect in ((self.blank,self.vector,None),(self.vector,self.blank,None),(self.vector,self.vector,0)):
            r = compare([a],[b],[self.file],[self.file],self.root)
            self.assertEqual(pipeline.difference_count(r),expect)
            if expect is None:
                for key in ('extra','missing','eventDifferences','pathComparison'):
                    self.assertNotIn(key,r[0])
            self.assertIn('changedPixelPercent',r[0])
        self.assertIsNone(pipeline.difference_count([{'issue':'extra render page'}]))

    def test_deskew(self):
        try:
            import numpy
        except ImportError:
            self.skipTest("optional NumPy")
        im = Image.new("L",(1000,550),255)
        d = ImageDraw.Draw(im)
        for first in (115,240):
            for line in range(first,first+41,10):
                d.line((40,line,960,line+11),0,2)
        for x in (40,510,960):
            y = 115 + round((x-40)*11/920)
            d.line((x,y,x,y+165),0,3)
        with patch.object(Image, "open",return_value=im):
            scan_guide._page.cache_clear()
            g=scan_guide.guide(1)
            self.addCleanup(scan_guide._page.cache_clear)
            self.assertEqual(len(g["systems"]),1)
            self.assertAlmostEqual(g["slope"],11/920,delta=.0015)
            self.assertEqual(len(g["systems"][0]["possible_bars"]),3)

    def test_section_checkpoint_and_failure(self):
        class Client:
            model = 'example#xhigh'
            provider = 'mock'
            tools = False
            fail = True
            ending = False
            def generate(inner,prompt,files):
                calls.append((prompt,files))
                if inner.fail and len(calls)==2:
                    raise RuntimeError("HTTP 429 sensitive text")
                xml = prompt.split('Draft:\n')[1].split('</score-partwise>')[0]+'</score-partwise>'
                if inner.ending and 'This is the last section' in prompt:
                    xml = xml.replace('</part>','<measure number="4"><forward><duration>3</duration></forward></measure></part>')
                return xml
        c=Client()
        def run(name):
            src = ([self.file],[self.blank])
            previous = dict(validated=True,pages=[self.file],diff=[self.file],xml=example(),
                            report=[{"eventDifferences":[{"source":None}]}])
            def fake(command,*args):
                Path(args[1]).touch()
            with (patch('pipeline.executable'),patch('pipeline.command',side_effect=fake),
                  patch('pipeline.pages',return_value=src),patch('sections.MAX_BYTES',1)):
                return pipeline.run_pass(self.root/name,src,c,previous,status=lambda s:None)
        calls=[]
        with self.assertRaisesRegex(RuntimeError,'429'):
            run('first')
        trace = (self.root/'first/generation-2-1.json').read_text()
        self.assertNotIn('sensitive text',trace)
        self.assertEqual(json.loads(trace)['category'],'rate_or_quota')
        self.assertEqual(len(calls[0][1]),2)
        self.assertNotIn('eventDifferences',calls[0][0])
        c.fail=False
        c.resume_from=self.root/'first'
        calls.clear()
        joined=run('second')
        self.assertEqual(len(calls),2)
        self.assertEqual(len(ET.fromstring(joined["xml"]).findall("part/measure")),3)
        self.assertTrue(json.loads((self.root/'second/section-1.checkpoint.json').read_text())['reused'])
        c.resume_from=self.root/'second'
        calls.clear()
        run('same')
        self.assertFalse(calls)
        (c.resume_from/'section-2.musicxml').write_text('damaged')
        run('modified')
        self.assertEqual(len(calls),1)
        c.model='example#medium'
        calls.clear()
        run('different-settings')
        self.assertEqual(len(calls),3)
        # The draft can miss a blank last measure. Only the last section may go past the draft's end.
        c.ending = True
        c.model='example#low'
        joined=run('blank-ending')
        self.assertEqual([m.get('number') for m in ET.fromstring(joined["xml"]).findall("part/measure")],list("1234"))


if __name__ == '__main__':
    unittest.main()
