import tempfile
import unittest
import zipfile
from pathlib import Path
from scripts.sync_internal_docs import manifest,slide_text


class SyncTests(unittest.TestCase):
    def test_stable_manifest_and_filters(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/'a.txt').write_text('v1')
            (root/'b.txt').symlink_to(root/'a.txt')
            (root/'~$temp.docx').write_text('tmp')
            (root/'skip.exe').write_text('skip')
            first=manifest(root)
            self.assertEqual(len(first),1)
            self.assertEqual(first[0]['path'],'')
            self.assertEqual(first,manifest(root))
            (root/'a.txt').write_text('v2')
            self.assertNotEqual(first,manifest(root))

    def test_slide_order(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'lesson.pptx'
            with zipfile.ZipFile(path,'w') as z:
                z.writestr('ppt/_rels/presentation.xml.rels','<r><a Id="b" Target="slides/two.xml"/><a Id="a" Target="slides/one.xml"/></r>')
                z.writestr('ppt/presentation.xml','<p xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sldId r:id="b"/><sldId r:id="a"/></p>')
                for name in ('one','two'):
                    z.writestr('ppt/slides/'+name+'.xml',f'<s><p><t>{name}</t></p></s>')
            self.assertIn('Slide 1\ntwo\n\nSlide 2\none',slide_text(path).decode())
