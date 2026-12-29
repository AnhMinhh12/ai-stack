"""Editable charts for the local adaptation of the slides skill."""
from io import BytesIO


def place_chart(slide, chart, *, beside_text=False, theme="executive"):
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE as Types, XL_LEGEND_POSITION
    from pptx.util import Inches, Pt

    from qwen_chat.reports import _normalize_chart_series, _render_embedded_charts

    kinds = {"bar": Types.COLUMN_CLUSTERED, "barh": Types.BAR_CLUSTERED,
             "grouped_bar": Types.COLUMN_CLUSTERED, "stacked_bar": Types.COLUMN_STACKED,
             "line": Types.LINE_MARKERS, "pie": Types.PIE, "donut": Types.DOUGHNUT}
    kind = chart["chart_type"]
    left, top, width, height = map(Inches, (.6, 1.5, 7.1 if beside_text else 12, 5.15))
    if kind not in kinds:
        rendered = _render_embedded_charts([chart])
        if not rendered:
            raise ValueError("Không dựng được biểu đồ " + chart["title"])
        pic = slide.shapes.add_picture(BytesIO(rendered[0][1]), left, top, width=width)
        if pic.height > height:
            pic.width = int(pic.width * height / pic.height)
            pic.height = height
        pic.left += (width - pic.width) // 2
        pic.top += (height - pic.height) // 2
        return

    labels, series = _normalize_chart_series(chart["labels"], chart.get("values"), chart.get("series"))
    if len(labels) != len(chart["labels"]) or (chart.get("series") and len(series) != len(chart["series"])):
        raise ValueError("Kiểm tra số điểm và chuỗi dữ liệu biểu đồ")
    circular = kind in {"pie", "donut"}
    if circular and len(series) > 1:
        raise ValueError("Dùng biểu đồ cột cho nhiều chuỗi dữ liệu")
    data = CategoryChartData()
    data.categories = labels
    for entry in series:
        data.add_series(entry["name"] or chart["title"], entry["values"])
    graph = slide.shapes.add_chart(kinds[kind], left, top, width, height, data).chart
    graph.font.name = "DejaVu Sans"
    graph.font.size = Pt(12 if beside_text else 14)
    graph.has_title = beside_text
    if beside_text:
        graph.chart_title.text_frame.text = chart["title"]
        graph.chart_title.text_frame.paragraphs[0].font.size = Pt(15)
    graph.has_legend = circular or len(series) > 1
    if graph.has_legend:
        graph.legend.position = XL_LEGEND_POSITION.BOTTOM
        graph.legend.include_in_layout = False
    if not circular and chart["unit"]:
        graph.value_axis.has_title = True
        graph.value_axis.axis_title.text_frame.text = chart["unit"]
    from qwen_chat.office.themes import palette as colors
    primary, accent, _ = colors(theme)
    palette = [accent, primary, "E39134", "5296BC", "8254AE", "A55243"]
    targets = graph.series[0].points if circular else graph.series
    for index, target in enumerate(targets):
        color = RGBColor.from_string(palette[index % len(palette)])
        if kind == "line":
            target.format.line.color.rgb = color
        else:
            target.format.fill.solid()
            target.format.fill.fore_color.rgb = color
    if len(labels) * len(series) <= 12:
        graph.plots[0].has_data_labels = True
        graph.plots[0].data_labels.show_value = True
        graph.plots[0].data_labels.font.size = Pt(11)


def add_sheet_charts(book, charts, references):
    """Give explicit Excel charts their own editable source ranges."""
    from openpyxl.chart import BarChart, DoughnutChart, LineChart, PieChart, Reference
    from openpyxl.utils import get_column_letter
    from qwen_chat.reports import _normalize_chart_series, _render_embedded_charts

    sheet = book.create_sheet("Bieu_do")
    sheet.column_dimensions["A"].width = 32
    row = 1
    formulas = set()
    for ci, chart in enumerate(charts):
        kind = chart["chart_type"]
        if kind == "combo":
            from openpyxl.drawing.image import Image
            rendered = _render_embedded_charts([chart])
            if not rendered:
                raise ValueError("Không dựng được biểu đồ kết hợp")
            image = Image(BytesIO(rendered[0][1]))
            image.width, image.height = 760, 440
            sheet.add_image(image, f"A{row}")
            row += 25
            continue
        labels, series = _normalize_chart_series(chart["labels"], chart.get("values"), chart.get("series"))
        if len(labels) != len(chart["labels"]) or (chart.get("series") and len(series) != len(chart["series"])):
            raise ValueError("Kiểm tra số điểm và chuỗi dữ liệu biểu đồ")
        if kind in {"pie", "donut"} and len(series) != 1:
            raise ValueError("Biểu đồ cơ cấu cần một chuỗi")
        graph = {"line": LineChart, "donut": DoughnutChart, "pie": PieChart}.get(kind, BarChart)()
        if isinstance(graph, BarChart):
            graph.type = "bar" if kind == "barh" else "col"
            if kind == "stacked_bar":
                graph.grouping = "stacked"
                graph.overlap = 100
        graph.title = chart["title"]
        graph.width, graph.height = 16, 9
        sheet.cell(row, 1, chart["title"])
        for i, label in enumerate(labels, 1):
            sheet.cell(row+i, 1, label)
        for col, entry in enumerate(series, 2):
            sheet.column_dimensions[get_column_letter(col)].width = 20
            sheet.cell(row, col, entry["name"] or chart["unit"] or "Giá trị")
            for i, val in enumerate(entry["values"], 1):
                ref = references.get((ci,col-2,i-1))
                cell = sheet.cell(row+i, col, ref or val)
                if ref:
                    formulas.add(cell)
        graph.add_data(Reference(sheet, min_col=2, max_col=len(series)+1, min_row=row,
                                 max_row=row+len(labels)), titles_from_data=True)
        graph.set_categories(Reference(sheet, min_col=1, min_row=row+1, max_row=row+len(labels)))
        sheet.add_chart(graph, f"{get_column_letter(len(series)+3)}{row}")
        row += max(21, len(labels)+3)
    return formulas
