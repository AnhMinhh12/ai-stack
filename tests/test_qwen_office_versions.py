import io
import json
import os
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from qwen_chat.office.artifacts import collect
from qwen_chat.office.metrics import bind_metrics, chart_links
from qwen_chat.office.versions import apply_changes, recent_files, publish, edit
from qwen_chat.reports import build_report_bytes


def model():
    return dict(fmt="xlsx", theme="executive", title="Theo dõi", sections=[dict(heading="Nhận xét")], summary="Tổng {{sum:1:1}} · {{ratio:1:1:2}}",
        tables=[dict(title="Chi tiết", headers=["Máy", "Kỳ", "SL"], rows=[
            ["A","T1",10],["A","T2",20],["B","T1",25],["B","T2",35]])],
        charts=[dict(title="SL",chart_type="grouped_bar", labels=["T1","T2"],
            series=[dict(name="A",values=[10,20]),dict(name="B",values=[25,35])])])


class Numbers(unittest.TestCase):
    def test_source_change_propagates(self):
        plan = model()
        self.assertEqual(bind_metrics(plan)[0]["summary"], "Tổng 30 · 50%")
        result = apply_changes(plan,[dict(path="tables.1.rows.1.3",value="25")])
        self.assertEqual(bind_metrics(result)[0]["summary"], "Tổng 45 · 75%")
        self.assertEqual(plan["tables"][0]["rows"][0][2],10)

    def test_no_guess(self):
        source = model()
        source["tables"] *= 2
        self.assertFalse(chart_links(source))
        with self.assertRaises(ValueError):
            apply_changes(model(),[dict(path="charts.1.series.1.values.1",value="999")])

    def test_single_series_links_by_unique_labels_and_values(self):
        plan = dict(
            fmt="xlsx", theme="executive", title="Báo cáo", sections=[], summary="",
            tables=[dict(title="Sản lượng", headers=["Máy", "Sản lượng (sp)", "Tỷ lệ (%)"], rows=[
                ["M01", 1200, "26.7%"], ["M02", 1500, "33.3%"], ["M03", 1800, "40.0%"]])],
            charts=[dict(title="Sản lượng các máy Q1", chart_type="bar",
                         labels=["M01", "M02", "M03"], values=[1200, 1500, 1800], unit="sp")],
        )
        self.assertEqual(chart_links(plan), {0: (0, [[(0, 1), (1, 1), (2, 1)]])})
        edited = apply_changes(plan, [dict(path="tables.1.rows.2.2", value="2100")])
        self.assertEqual(edited["tables"][0]["rows"][1][1], 2100)
        self.assertEqual(edited["charts"][0]["values"], [1200, 2100, 1800])
        # Ambiguous duplicate value columns must still refuse to guess.
        ambiguous = dict(plan, tables=[dict(title="T", headers=["Máy", "Cột A", "Cột B"], rows=[
            ["M01", 1200, 1200], ["M02", 1500, 1500], ["M03", 1800, 1800]])])
        self.assertFalse(chart_links(ambiguous))

    def test_inconsistent(self):
        with self.assertRaisesRegex(ValueError,"dòng 2"):
            bind_metrics({"tables":[dict(title="T",headers=["Kỳ","SL"],rows=[["A",5],["B",10]])],
                          "charts":[dict(title="SL",labels=["A","B"],values=[5,11])]})
        with self.assertRaisesRegex(ValueError,"tổng 90"):
            bind_metrics({"charts":[dict(chart_type="donut",unit="%",labels=["A","B"],values=[50,40])]})
        plan=model()
        plan["charts"][0]["series"][1]["values"]=[0,0]
        with self.assertRaisesRegex(ValueError,"mẫu số"):
            bind_metrics(plan)

    def test_disallow_paths_and_user_links(self):
        for path in ("filename","tables.0","sections.__class__","tables.1.rows.0.2"):
            with self.assertRaises(ValueError):
                apply_changes(model(),[dict(path=path,value="x")])
        url="/api/v1/files/"+"a"*36+"/content"
        self.assertFalse(recent_files([dict(role="user",content=url)]))
        self.assertEqual(recent_files([dict(role="assistant",content=url)]),["a"*36])
        out={}
        collect(out,"edit_office_file",dict(ok=True,filename="a-v2.docx",download_url=url))
        self.assertEqual(out[url],"a-v2.docx")

    @unittest.skipUnless(find_spec("pptx"),"requires pptx")
    def test_theme_and_real_page_numbers(self):
        for theme in ("industrial","htmp","minimal","executive"):
            layout={}
            data,_,_=build_report_bytes(fmt="pptx",theme=theme,layout=layout,kpis=[dict(label="A",value="3")],
                                         sections=[dict(heading="Kỳ 1",bullets=["a","b"])])
            self.assertEqual(layout["3"],["sections.1"])
            with ZipFile(io.BytesIO(data)) as z:
                self.assertEqual(any(n.startswith("ppt/media/") for n in z.namelist()), theme=="htmp")


class Storage(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(find_spec("openpyxl"),"requires openpyxl")
    async def test_save_edit_and_owner(self):
        from openpyxl import load_workbook
        records={}
        class Files:
            @staticmethod
            async def insert_new_file(uid,form):
                rec = SimpleNamespace(user_id=uid,**json.loads(json.dumps(vars(form))))
                records[form.id]=rec
                return rec

            @staticmethod
            async def get_file_by_id_and_user_id(fid,uid):
                return records.get(fid)

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{"QWEN_OFFICE_VISION":"0"}), patch.dict(sys.modules,{
            "open_webui.config":SimpleNamespace(UPLOAD_DIR=folder),
            "open_webui.models.files":SimpleNamespace(FileForm=SimpleNamespace,Files=Files)
        }):
            result=await publish("owner",model())
            fid=result["file_id"]
            original=Path(records[fid].path).read_bytes()
            with self.assertRaises(ValueError):
                await edit("stranger",[fid])
            with self.assertRaises(ValueError):
                await edit("owner",[],fid)
            desc=await edit("owner",[fid])
            self.assertEqual(desc["selection"]["layout"]["Chi tiết"]["first_data_row"],3)
            result=await edit("owner",[fid],changes=[dict(path="tables.1.rows.1.3",value="25")])
            rec=records[result["file_id"]]
            self.assertEqual((rec.meta["version"],rec.meta["parent_id"]),(2,fid))
            self.assertEqual(rec.filename, records[fid].filename)
            self.assertNotIn("-v2", rec.filename)
            self.assertEqual(Path(records[fid].path).read_bytes(),original)
            book=load_workbook(io.BytesIO(Path(rec.path).read_bytes()))
            self.assertEqual(book["Chi tiết"]["C3"].value,25)
            self.assertEqual(book["Bieu_do"]["B2"].value,"='Chi tiết'!C3")


if __name__=="__main__":
    unittest.main()
