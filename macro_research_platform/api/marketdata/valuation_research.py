"""One formula schedule for the research panel and its live Excel cross-check."""
import math
from statistics import median

from openpyxl import Workbook
from openpyxl.styles import Font
from .excel_cache import workbook_evaluator


def historical_median(history):
    values = [x for x in history or [] if type(x) in (int, float) and math.isfinite(x)]
    return median(values) if len(values) >= 3 else None


def research(inp, val, workbook=None):
    live = workbook is not None
    wb = workbook if live else Workbook()
    ws = wb.create_sheet("Research cross-check") if live else wb.active
    a = val["assumptions"]
    kind = val["model"]
    measures = []
    cap = inp.get("market_cap_fin_ccy")
    if cap is None and inp.get("currency") and inp["currency"] == inp.get("price_currency"):
        cap = inp.get("market_cap")

    def driver(label, value, tab=None, row_label=None):
        if live and tab:
            row = next(c.row for c in wb[tab]["A"] if c.value == row_label)
            value = f"={tab}!B{row}"
        ws.append([label, value])
        return f"B{ws.max_row}"

    def measure(label, unit, condition, expression):
        ws.append([label, f'=IF({condition},{expression},"")', unit])
        measures.append((label, unit, f"B{ws.max_row}"))
        return measures[-1][2]

    ws.append(["Research cross-check", "Value", "Unit"])
    if kind == "fcff":
        method = "Operating earnings power"
        source = "Morgan Stanley Investment Management, Opportunities and Expectations; AQR, Quality Minus Junk."
        basis = "Capitalises flat after-tax operating earnings at the selected initial WACC. Maintenance investment offsets depreciation."
        revenue = driver("Starting revenue", inp.get("revenue"), "Inputs", "Revenue, valuation base period")
        if inp.get("cyclical"):
            margin = driver("Historical median operating margin", historical_median(inp.get("margin_history")))
            basis += " Cyclical margin uses at least three fiscal observations."
        else:
            margin = driver("Starting operating margin", a["margin_now"], "Inputs", "Operating margin today")
        tax = driver("Starting tax rate", a["tax_now"], "Inputs", "Tax rate today")
        k = driver("Initial WACC", a["discount"], "Inputs", "WACC today")
        ev = driver("Enterprise value", val["enterprise_value"], "Model", "Enterprise value")
        raw = driver("Equity before floor", None if val.get("equity_negative") else val["equity_value"], "Model", "Equity before floor")
        market = driver("Market equity in reporting currency", cap)
        roic = driver("Historical median ROIC ex goodwill", historical_median(inp.get("roic_history")))
        steady = measure("No-growth operating value", (inp.get("currency") or "Reporting currency") + " m",
                         f"AND({revenue}>0,{margin}>0,ISNUMBER({tax}),{tax}<1,{k}>0)", f"{revenue}*{margin}*(1-{tax})/{k}/1000000")
        measure("Share of selected enterprise value above no-growth value", "%", f"AND(ISNUMBER({steady}),{ev}>0)", f"100*(1-{steady}*1000000/{ev})")
        measure("Share of market equity above steady-state equity", "%", f"AND(ISNUMBER({steady}),ISNUMBER({raw}),{raw}>=0,{market}>0)", f"100*(1-({steady}*1000000+{raw}-{ev})/{market})")
        measure("Median historical ROIC (ex goodwill) less selected WACC", "pp", f"ISNUMBER({roic})", f"100*({roic}-{k})")
    elif kind == "excess_return":
        method = "Bank equity and distribution capacity"
        source = "Moriah steady-state model; distribution valuation precedent: Citigroup and Goldman Sachs, Washington Mutual / Providian S-4."
        basis = "Assumes stable ROE immediately. Regulatory capital can constrain distributions."
        roe = driver("Stable ROE", a["roe_terminal"], "Inputs", "Stable ROE")
        g = driver("Stable growth", a["terminal_growth"], "Inputs", "Stable growth")
        k = driver("Cost of equity", a["cost_of_equity"], "Inputs", "Initial cost of equity")
        market = driver("Market equity in reporting currency", cap)
        book = driver("Common book equity", val["book_value"], "Inputs", "Opening book equity")
        valid = f"AND({k}>{g},{roe}>0,{roe}>={g})"
        measure("Steady-state justified price / book", "×", valid, f"({roe}-{g})/({k}-{g})")
        measure("Observed price / book", "×", f"AND({book}>0,{market}>0)", f"{market}/{book}")
        measure("Sustainable distribution of earnings", "%", valid, f"100*(1-{g}/{roe})")
    elif kind == "ddm":
        method = "Dividend capacity and market expectations"
        source = "Moriah constant-growth model; comparative dividend-discount precedent: Citigroup and Goldman Sachs, Washington Mutual / Providian S-4."
        basis = "Applies mature dividend growth and cost of equity immediately. Price-implied growth requires comparable currencies."
        d = driver("Starting dividend", val["dps"], "Inputs", "Base dividend per share")
        g = driver("Stable growth", a["terminal_growth"], "Inputs", "Stable growth")
        k = driver("Mature cost of equity", a["cost_of_equity_terminal"], "Inputs", "Mature cost of equity")
        price = driver("Market quote", val.get("price"), "Inputs", "Quoted share price")
        ccy = a.get("cashflow_currency")
        measure("Stable dividend value per share", ccy or "Model currency", f"AND({d}>0,{k}>{g},{g}>-1)", f"{d}*(1+{g})/({k}-{g})")
        condition = f"AND({price}>0,{d}>0)" if ccy and ccy == inp.get("price_currency") else "0"
        measure("Perpetual dividend growth implied by the quote", "%", condition, f"100*({price}*{k}-{d})/({price}+{d})")
        measure("Selected perpetual dividend growth", "%", f"ISNUMBER({g})", f"100*{g}")
    else:
        raise ValueError("Unknown valuation model")

    if live:
        ws.append(["Method", method])
        ws.append(["Basis", basis])
        ws.append(["Research", source])
        ws.freeze_panes = "B2"
        ws.column_dimensions["A"].width = 56
        ws.column_dimensions["B"].width = 60
        from openpyxl.styles import Alignment
        for cell in ws["B"]:
            cell.alignment = Alignment(wrap_text=True)
            cell.number_format = "#,##0.00"
        for row in (ws.max_row-1, ws.max_row):
            ws.row_dimensions[row].height = 48
        for cell in ws[1]:
            cell.font = Font(bold=True)
        return
    evaluate = workbook_evaluator(wb)
    results = []
    for label, unit, address in measures:
        result = evaluate(ws.title, address)
        results.append({"label": label, "unit": unit, "value": None if result == "" else result})
    return {"method": method, "source": source, "basis": basis, "measures": results}
