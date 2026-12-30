import io
import shutil
import json
import unittest
from importlib.util import find_spec
from zipfile import ZipFile

from qwen_chat.office import office_hint
from qwen_chat.office.artifacts import collect, finalize
from qwen_chat.office.preview import workbook_preview
from qwen_chat.reports import build_report_bytes
from qwen_chat.tool_selection import offer_output_tools


class OfficeSkills(unittest.TestCase):
    def test_selection(self):
        for query, fmt in (("Tạo bảng Excel", "xlsx"), ("Soạn Word", "docx"), ("Tạo 15 slide", "pptx")):
            messages = [dict(role="user",content=query)]
            self.assertTrue(offer_output_tools(messages))
            hint = office_hint(messages)
            self.assertIn("format=" + fmt, hint)
            self.assertEqual(hint.count("format="), 1)
            self.assertEqual(office_hint(messages + [dict(role="user",content="làm đi")]), hint)
            self.assertFalse(office_hint(messages + [dict(role="user",content="tin mới")]))
        self.assertFalse(office_hint([dict(role="user",content="vẽ biểu đồ")]))

    def test_output(self):
        files = {}
        url = "/api/v1/files/" + "a"*36 + "/content"
        result = dict(ok=True, filename="demo.docx", download_url=url)
        collect(files, "generate_report_file", json.dumps(result))
        collect(files, "run_code", {"ok": True, "outputs": [result]})
        collect(files, "generate_report_file", {**result, "download_url": "https://example.org"})
        self.assertEqual(len(files), 1)
        part = {"type":"output_text", "text":f"[Tải]({url})\n\nBàn giao ca."}
        output = [{"type":"message","content":[part]}]
        finalize(output, files, str)
        self.assertEqual(part["text"],f"Bàn giao ca.\n\n[Tải demo.docx]({url})")
        output = []
        finalize(output, files, str)
        self.assertIn(url,output[-1]["content"][0]["text"])

    def report(self,fmt):
        return build_report_bytes(fmt=fmt,title="Kế hoạch",sections=[dict(heading="Kết quả", paragraphs=["Ca A"])],
            tables=[dict(title="Dữ liệu",headers=["Mã","Sản lượng"],rows=[["001",10],["=1+2",20]])],
            charts=[dict(title="Kế hoạch",labels=["T1","T2"],values=[10,20],chart_type="bar")])[0]

    @unittest.skipUnless(find_spec("openpyxl"), "openpyxl")
    def test_xlsx(self):
        from openpyxl import load_workbook
        data = self.report("xlsx")
        book = load_workbook(io.BytesIO(data))
        self.assertEqual(book["Dữ liệu"]["A4"].data_type,"s")
        self.assertEqual(book["Dữ liệu"]["B5"].value,"=SUM(B3:B4)")
        self.assertEqual(book["Dữ liệu"]["A3"].value,"001")
        self.assertEqual(len(book["Bieu_do"]._charts),1)
        self.assertEqual(json.loads(workbook_preview(data))["count"],3)

    @unittest.skipUnless(find_spec("pptx") and find_spec("pypdfium2") and shutil.which("soffice"),
                         "requires PowerPoint, PDFium and LibreOffice")
    def test_preview_renders_every_slide(self):
        from qwen_chat.reports import _docx_bytes_to_pdf_via_libreoffice, _preview_payload, verified_slide_count

        deck = self.report("pptx")
        pdf = _docx_bytes_to_pdf_via_libreoffice(deck, "pptx")
        self.assertTrue(pdf and pdf.startswith(b"%PDF"))
        payload, kind = _preview_payload(pdf)
        self.assertEqual(kind, "json")
        pages = json.loads(payload)
        self.assertEqual(len(pages), verified_slide_count(deck))
        self.assertTrue(pages and all(page.startswith("/9j/") for page in pages))

    @unittest.skipUnless(find_spec("pptx"), "pptx")
    def test_pptx(self):
        with ZipFile(io.BytesIO(self.report("pptx"))) as deck:
            self.assertIn("ppt/charts/chart1.xml",deck.namelist())
            self.assertTrue(any(n.endswith(".xlsx") for n in deck.namelist()))

    @unittest.skipUnless(find_spec("docx"), "docx")
    def test_docx(self):
        from docx import Document
        doc = Document(io.BytesIO(self.report("docx")))
        self.assertIn("Kết quả", [p.text for p in doc.paragraphs if p.style.name == "Heading 1"])
        self.assertAlmostEqual(doc.sections[0].page_width.mm,210,delta=.1)


if __name__ == "__main__":
    unittest.main()
