"""Bind repeated figures to chart series, never infer missing units or formulas."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import re

TOKEN = re.compile(r"\{\{(sum|ratio):(\d+):(\d+)(?::(\d+))?\}\}")


def number(value):
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        return None
    return n if n.is_finite() else None


def bind_metrics(source):
    plan = deepcopy(source)
    charts = plan.get("charts") or []
    checks = set()

    def total(chart, series):
        if not 1 <= chart <= len(charts):
            raise ValueError("Chỉ số biểu đồ ngoài phạm vi")
        data = charts[chart-1]
        groups = data.get("series") or [data]
        if not 1 <= series <= len(groups):
            raise ValueError("Chỉ số chuỗi ngoài phạm vi")
        values = [number(v) for v in groups[series-1]["values"]]
        if not values or None in values:
            raise ValueError("Chuỗi dữ liệu thiếu số")
        return sum(values)

    def resolve(match):
        op, chart, series, divisor = match.groups()
        n = total(int(chart), int(series))
        if op == "ratio":
            if not divisor:
                raise ValueError("Tỷ lệ cần chỉ số chuỗi mẫu số")
            base = total(int(chart), int(divisor))
            if not base:
                raise ValueError("Không thể tính tỷ lệ với mẫu số 0")
            n = 100 * n / base
        elif divisor:
            raise ValueError("Tổng chỉ cần chỉ số biểu đồ và chuỗi")
        checks.add(match.group())
        return f"{n:,.2f}".rstrip("0").rstrip(".").translate(str.maketrans(",.", ".,")) + ("%" if op == "ratio" else "")

    def replace(value):
        if isinstance(value, dict):
            return {k: replace(v) for k,v in value.items()}
        if isinstance(value, list):
            return [replace(v) for v in value]
        if isinstance(value, str):
            result = TOKEN.sub(resolve, value)
            if "{{sum:" in result or "{{ratio:" in result:
                raise ValueError("Liên kết số liệu sai cú pháp")
            return result
        return value

    for key in ("title", "subtitle", "summary", "kpis", "sections"):
        if key in plan:
            plan[key] = replace(plan[key])

    for idx, chart in enumerate(charts, 1):
        labels = [str(v).strip() for v in chart["labels"]]
        groups = chart.get("series") or [chart]
        for si, series in enumerate(groups, 1):
            values = [number(v) for v in series["values"]]
            if len(values) != len(labels) or None in values:
                raise ValueError(f"Biểu đồ {idx} thiếu giá trị hoặc lệch số nhãn")
            if chart.get("chart_type") in {"pie","donut"} and str(chart.get("unit")).strip() == "%":
                if min(values) < 0 or abs(sum(values)-100) > Decimal("0.1"):
                    raise ValueError(f"Biểu đồ {idx} có cơ cấu phần trăm không hợp lệ, tổng {sum(values)}%")
                checks.add(f"percent:{idx}")
            name = series.get("name") or chart.get("title")
            for table in plan.get("tables") or []:
                rows = table.get("rows", [])
                headers = table.get("headers", [])
                if not name or name not in headers[1:] or not rows:
                    continue
                if labels != [str(row[0]).strip() if row else "" for row in rows]:
                    continue
                col = headers.index(name, 1)
                for r, (row, expected) in enumerate(zip(rows, values), 1):
                    if len(row) <= col or number(row[col]) != expected:
                        raise ValueError(f"Biểu đồ {idx}, chuỗi {si} khác bảng {table.get('title')} tại dòng {r}")
                checks.add(f"table:{idx}:{si}")
    return plan, sorted(checks)


def chart_links(plan):
    """Match every category and series to one unambiguous source range."""
    links = {}
    for ci, chart in enumerate(plan.get("charts") or []):
        labels = list(map(str, chart["labels"]))
        series = chart.get("series") or [chart]
        names = [s.get("name") or chart.get("title") for s in series]
        if len(set(labels)) != len(labels) or len(set(names)) != len(names):
            continue
        expected = [[number(v) for v in group["values"]] for group in series]
        if any(len(group) != len(labels) or None in group for group in expected):
            continue
        matches = []
        for ti, table in enumerate(plan.get("tables") or []):
            rows, headers = table["rows"], table["headers"]
            if not rows or len(headers) > 100 or any(len(row) != len(headers) for row in rows):
                continue
            if len(rows) == len(labels) and all(headers.count(n) == 1 for n in names):
                for col in range(len(headers)):
                    by_label = {str(row[col]): ri for ri, row in enumerate(rows)}
                    if set(by_label) == set(labels):
                        matches.append((ti, [[(by_label[label], headers.index(n)) for label in labels] for n in names]))
            elif len(rows) == len(labels) and len(series) == 1:
                for lcol in range(len(headers)):
                    by_label = {str(row[lcol]): ri for ri, row in enumerate(rows)}
                    if set(by_label) != set(labels):
                        continue
                    for vcol in range(len(headers)):
                        if vcol == lcol:
                            continue
                        coords = [(by_label[label], vcol) for label in labels]
                        if [number(rows[r][c]) for r, c in coords] == expected[0]:
                            matches.append((ti, [coords]))
            if len(series) < 2 or len(labels) < 2 or len(rows) != len(labels)*len(series):
                continue
            columns = list(zip(*rows))
            keys = [i for i,c in enumerate(columns) if set(map(str,c)) == set(labels)]
            groups = [i for i,c in enumerate(columns) if set(map(str,c)) == set(names)]
            if len(keys) != 1 or len(groups) != 1 or keys == groups:
                continue
            by_pair = {(str(row[groups[0]]),str(row[keys[0]])):ri for ri,row in enumerate(rows)}
            if len(by_pair) != len(rows):
                continue
            for col in range(len(headers)):
                indices = [[(by_pair[n,label],col) for label in labels] for n in names]
                if [[number(rows[r][c]) for r,c in group] for group in indices] == expected:
                    matches.append((ti,indices))
        if len(matches) == 1:
            ti, indices = matches[0]
            if [[number(plan["tables"][ti]["rows"][r][c]) for r,c in group] for group in indices] == expected:
                links[ci] = matches[0]
    return links


def sync_values(source, edited):
    for ci, (ti, indices) in chart_links(source).items():
        chart = edited["charts"][ci]
        original = source["charts"][ci]
        old_series = original.get("series") or [original]
        for si, group in enumerate(chart.get("series") or [chart]):
            for k, (row, col) in enumerate(indices[si]):
                value = number(edited["tables"][ti]["rows"][row][col])
                before = number(old_series[si]["values"][k])
                current = number(group["values"][k])
                if value is None or current not in {before, value}:
                    raise ValueError("Sửa ô nguồn của biểu đồ liên kết thay vì sửa riêng biểu đồ")
                if value != before:
                    group["values"][k] = int(value) if value == value.to_integral_value() else float(value)
