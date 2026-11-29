"""
DCF → Excel: the same FCFF model as dcf.value(), written as live formulas so the user can
change any input in Excel and watch the value update. Inputs (blue) on one sheet, the
projection, terminal value and equity bridge as formulas on the other.
"""
from __future__ import annotations

import io
import math
from typing import Any, Dict, List, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BLUE = Font(color="1F4E9E")
BOLD = Font(bold=True)
HEAD = PatternFill("solid", fgColor="1F1F1F")
HEAD_FONT = Font(bold=True, color="FFA028")
PCT, NUM, X = "0.00%", "#,##0", "0.00"


def _fcff_workbook(inp: Dict[str, Any], val: Dict[str, Any]) -> Tuple[Workbook, Dict[str, str]]:
    """Returns the .xlsx bytes and a map {name: formula} for the key outputs (used in tests)."""
    a = val["assumptions"]
    N, hg = int(a["years"]), int(a["high_growth_years"])
    three = a.get("method") == "three_stage"
    F = int(a.get("fade_years") or 0) if three else 0           # fade-stage years after the explicit forecast
    hl = a.get("growth_half_life")                            # two- and three-stage both decay (dcf.GROWTH_DECAY_TWO_STAGE)
    half = "0.5" if a.get("mid_year", True) else "1"          # mid-year or end-of-year discounting
    wb = Workbook()
    ws = wb.active
    ws.title = "Inputs"
    ws["A1"], ws["A1"].font = f"DCF — {inp.get('name') or inp['symbol']} ({inp['symbol']})", Font(bold=True, size=13)
    ws["A2"] = f"Reporting currency {inp.get('currency')} · values in units of that currency · blue cells are inputs"
    rows: List[Tuple[str, str, Any, str]] = [
        # key, label, value, number format
        ("rev0", "Revenue, valuation base period", inp["revenue"], NUM),
        ("m0", "Operating margin today", a["margin_now"], PCT),
        ("mT", "Target operating margin (year N)", a["target_margin"], PCT),
        ("g1", "Revenue growth, year 1", a["growth_y1"], PCT),
        ("g0", f"Revenue growth, years 2–{hg}", a["growth"], PCT),
        ("gT", "Terminal growth", a["terminal_growth"], PCT),
        ("t0", "Tax rate today", a["tax_now"], PCT),
        ("tT", "Tax rate, terminal", a["tax_terminal"], PCT),
        ("stc", "Sales-to-capital", a["sales_to_capital"], X),
        ("wc", "Operating working capital / revenue", a.get("working_capital_ratio") or 0.0, PCT),
        *([("anchor", "Net capex / revenue (forecast anchor)", a["reinvestment_to_revenue"], PCT)]
          if a.get("reinvestment_anchor_years") is not None else []),
        ("ronic", "Return on new capital (terminal)", a["ronic"], PCT),
        *([("ron0", "Return on new capital, start of the fade", a["ronic_fade_start"], PCT),
           ("shape", "RONIC fade shape (1 = linear)", a.get("ronic_fade_shape", 1.0), X)] if F else []),
        *([("hl", "Growth half-life after the consensus years", hl, X)] if hl else []),
        ("r", "WACC today", a["discount"], PCT),
        ("rT", "WACC in stable growth", a["discount_terminal"], PCT),
        ("debt", "Debt" + (" incl. leases" if a.get("include_leases") else ""), -val["bridge"]["debt"], NUM),
        ("cash", "Cash & short-term investments", val["bridge"]["cash"], NUM),
        ("inv", "Stakes in other companies", val["bridge"]["investments"], NUM),
        ("mi", "Minority interest", -val["bridge"]["minority_interest"], NUM),
        ("shares", "Shares used in valuation", inp["shares"], NUM),
        ("price", f"Share price ({inp.get('price_currency')})", inp.get("price"), "#,##0.00"),
    ]
    ref: Dict[str, str] = {}
    for i, (k, label, v, fmt) in enumerate(rows, start=4):
        if (v is None and k != "price") or (v is not None and (type(v) not in (float, int) or not math.isfinite(v))):
            raise ValueError(f"Invalid model input: {label}")
        ws.cell(i, 1, label)
        c = ws.cell(i, 2, v)
        c.font, c.number_format = BLUE, fmt
        ref[k] = f"Inputs!$B${i}"
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 38, 18
    note = 4 + len(rows) + 1
    ws.cell(note, 1, "Sources and method").font = BOLD
    for j, line in enumerate([
        f"Financials: {inp.get('source')}", f"Risk-free: {inp.get('risk_free_source')}", f"ERP: {inp.get('erp_source')}",
        *([f"Analyst operating view: {inp['analyst_view'].capitalize()} (editable assumptions)"] if inp.get("analyst_view") else []),
        *([inp["analyst_view_note"]] if inp.get("analyst_view_note") else []),
        *[f"Default {label}: {inp[key]}" for key, label in (
            ("growth_source", "revenue growth"), ("target_margin_source", "operating margin"),
            ("sales_to_capital_source", "sales-to-capital")) if inp.get(key)],
        *[f"Industry {field.replace('_', ' ')} benchmark: {file}" for field in
          ("margin", "sales_to_capital", "debt_ratio")
          if (file := (inp.get("industry_benchmark") or {}).get(field + "_file"))],
        f"Beta: {inp.get('beta_source')}", "FCFF = NOPAT − reinvestment (Δrevenue ÷ sales-to-capital), mid-year discounting.",
        "Terminal value = NOPAT(N+1) × (1 − g ÷ RONIC) ÷ (WACC_stable − g) (value-driver formula)"
        + ("; with RONIC = WACC this is NOPAT ÷ WACC — growth adds no value." if three else "."),
        *([f"Fade stage: {F} years after year {N}; NOPAT grows at the fading rate, reinvestment = growth ÷ RONIC, "
           "RONIC moving from today's return to the cost of capital (Morningstar's three-stage structure)."] if F else []),
        ("Growth: year 1, then years 2–%d at the second rate, then decaying toward terminal growth with a %.1f-year half-life."
         % (hg, hl)) if hl else
        "Growth: year 1, then years 2–%d at the second rate, then a linear fade to terminal growth by year %d." % (hg, N),
        "WACC moves linearly from today's to the stable-growth rate over the fade years."]):
        ws.cell(note + 1 + j, 1, line)

    # Link CAPM inputs to the existing WACC cells unless the analyst supplied a flat discount rate.
    w = val.get("wacc") or {}
    capm = w.get("ke_method") == "capm" and a.get("beta_terminal") is not None
    if capm:
        start = ws.max_row + 2
        ws.cell(start, 1, "Cost of capital assumptions").font = BOLD
        drivers = [
            ("Risk-free rate", w["risk_free"], PCT), ("Levered beta", w["beta"], X),
            ("Mature market risk premium", w["market_risk_premium"], PCT),
            ("Country risk premium", w["country_risk_premium"], PCT),
            ("Governance risk premium", w["governance_risk_premium"], PCT),
            ("Equity weight", w["weight_equity"], PCT),
            ("Pre-tax cost of debt", inp["cost_of_debt"], PCT),
            ("Marginal tax rate", inp["tax_marginal"], PCT),
            ("Cost of equity floor", 0.05, PCT),
        ]
        for row, (label, value, fmt) in enumerate(drivers, start+1):
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"Invalid cost of capital input: {label}")
            ws.cell(row, 1, label)
            cell = ws.cell(row, 2, value)
            cell.font, cell.number_format = BLUE, fmt
        rf, beta, mrp, crp, gov, equity, kd, tax, floor = (f"B{i}" for i in range(start+1,start+10))
        for key,b in (("r", beta), ("rT", f"IF({beta}<0.8,0.8,IF({beta}>1.2,1.2,{beta}))")):
            addr = ref[key].replace("Inputs!", "").replace("$", "")
            ws[addr] = f"={equity}*MAX({floor},{rf}+{b}*{mrp}+{crp}+{gov})+(1-{equity})*{kd}*(1-{tax})"
            ws[addr].font = Font(color="172B40")
            ws[addr].number_format = PCT

    m = wb.create_sheet("Model")
    m["A1"], m["A1"].font = "Projection (formulas — edit the Inputs sheet)", Font(bold=True, size=13)
    labels = ["Year", "Revenue growth", "Revenue", "Operating margin", "EBIT", "Tax rate", "NOPAT", "Return on new capital",
              "Reinvestment rate", "Reinvestment", "FCFF", "Discount rate", "Discount factor (end of year)", "Discount factor (mid-year)", "PV of FCFF"]
    R = {lab: 3 + i for i, lab in enumerate(labels)}
    for lab, row in R.items():
        m.cell(row, 1, lab).font = BOLD if lab in ("Year", "FCFF", "PV of FCFF") else Font()
    m.cell(R["Year"], 2, 0)
    m.cell(R["Revenue"], 2, f"={ref['rev0']}")
    m.cell(R["Discount factor (end of year)"], 2, 1)
    for y in range(1, N + F + 1):
        col, prev = get_column_letter(2 + y), get_column_letter(1 + y)
        c = lambda lab: f"{col}{R[lab]}"
        p = lambda lab: f"{prev}{R[lab]}"
        if y == 1:
            g = f"={ref['g1']}"
        elif y <= hg:
            g = f"={ref['g0']}"
        elif hl:
            g = (f"={ref['gT']}+({ref['g0']}-{ref['gT']})*0.5^({y - hg}/{ref['hl']})" if three else
                 f"={ref['gT']}+({ref['g0']}-{ref['gT']})*(0.5^({y - hg}/{ref['hl']})-0.5^({N - hg}/{ref['hl']})*{y - hg}/{N - hg})")
        else:
            g = f"={ref['g0']}+({ref['gT']}-{ref['g0']})*{min(1.0, (y - hg) / (N - hg))}"
        r_y = f"={ref['r']}" if y <= hg else f"={ref['r']}+({ref['rT']}-{ref['r']})*{min(1.0, (y - hg) / (N - hg))}"
        if y > N:                                    # fade stage: value-driver cash flows
            k = y - N
            cells = {
                "Year": y, "Revenue growth": g, "Revenue": f"={p('Revenue')}*(1+{c('Revenue growth')})",
                "Tax rate": f"={ref['tT']}",
                "NOPAT": f"=IF({p('NOPAT')}>0,{p('NOPAT')}*(1+{c('Revenue growth')}),{c('Revenue')}*{ref['mT']}*(1-{ref['tT']}))",
                "EBIT": f"={c('NOPAT')}/(1-{c('Tax rate')})",
                "Operating margin": f"={c('EBIT')}/{c('Revenue')}",
                "Return on new capital": f"={ref['rT']}+({ref['ron0']}-{ref['rT']})*{1 - k / F}^{ref['shape']}",
                "Reinvestment rate": f"=IF({c('Revenue growth')}/{c('Return on new capital')}<0.95,{c('Revenue growth')}/{c('Return on new capital')},0.95)",
                "Reinvestment": f"=IF({p('NOPAT')}>0,{c('NOPAT')}*{c('Reinvestment rate')},{c('Revenue')}/{ref['stc']}-{p('Revenue')}/{ref['stc']})",
                "FCFF": f"={c('NOPAT')}-{c('Reinvestment')}",
                "Discount rate": r_y,
                "Discount factor (end of year)": f"={p('Discount factor (end of year)')}/(1+{c('Discount rate')})",
                "Discount factor (mid-year)": f"={p('Discount factor (end of year)')}/(1+{c('Discount rate')})^{half}",
                "PV of FCFF": f"={c('FCFF')}*{c('Discount factor (mid-year)')}",
            }
            for lab, v in cells.items():
                cell = m.cell(R[lab], 2 + y, v)
                cell.number_format = PCT if lab in ("Revenue growth", "Operating margin", "Tax rate", "Discount rate", "Return on new capital", "Reinvestment rate") else \
                    ("0.0000" if lab.startswith("Discount factor") else ("0" if lab == "Year" else NUM))
            continue
        margin_fraction = min(1.0, y / a["margin_fade_years"]) if a.get("margin_fade_years") else y / N
        reinvestment = f"=({c('Revenue')}-{p('Revenue')})/{ref['stc']}"
        anchor_years = a.get("reinvestment_anchor_years")
        if anchor_years is not None and y <= anchor_years:
            weight = 1 - (y - 1) / anchor_years
            reinvestment = f"={weight}*({ref['anchor']}*{c('Revenue')}+{ref['wc']}*({c('Revenue')}-{p('Revenue')}))+{1-weight}*({c('Revenue')}-{p('Revenue')})/{ref['stc']}"
        cells = {
            "Year": y, "Revenue growth": g, "Revenue": f"={p('Revenue')}*(1+{c('Revenue growth')})",
            "Operating margin": f"={ref['m0']}+({ref['mT']}-{ref['m0']})*{margin_fraction}",
            "EBIT": f"={c('Revenue')}*{c('Operating margin')}",
            "Tax rate": f"={ref['t0']}+({ref['tT']}-{ref['t0']})*{y}/{N}",
            # no tax shield on operating losses, as in the app's model
            "NOPAT": f"=IF({c('EBIT')}>0,{c('EBIT')}*(1-{c('Tax rate')}),{c('EBIT')})",
            "Reinvestment": reinvestment,
            "FCFF": f"={c('NOPAT')}-{c('Reinvestment')}",
            "Discount rate": r_y,
            "Discount factor (end of year)": f"={p('Discount factor (end of year)')}/(1+{c('Discount rate')})",
            "Discount factor (mid-year)": f"={p('Discount factor (end of year)')}/(1+{c('Discount rate')})^{half}",
            "PV of FCFF": f"={c('FCFF')}*{c('Discount factor (mid-year)')}",
        }
        for lab, v in cells.items():
            cell = m.cell(R[lab], 2 + y, v)
            cell.number_format = PCT if lab in ("Revenue growth", "Operating margin", "Tax rate", "Discount rate") else \
                ("0.0000" if lab.startswith("Discount factor") else ("0" if lab == "Year" else NUM))
    last = get_column_letter(2 + N + F)
    first = get_column_letter(3)
    out_row = R["PV of FCFF"] + 2
    outs = [
        ("PV of explicit cash flows", f"=SUM({first}{R['PV of FCFF']}:{last}{R['PV of FCFF']})", NUM),
        ("NOPAT in year N+1", (f"=IF({last}{R['NOPAT']}>0,{last}{R['NOPAT']}*(1+{ref['gT']}),{last}{R['Revenue']}*(1+{ref['gT']})*{ref['mT']}*(1-{ref['tT']}))"
                               if three else f"={last}{R['Revenue']}*(1+{ref['gT']})*{ref['mT']}*(1-{ref['tT']})"), NUM),
        ("Terminal FCFF (after reinvestment g ÷ RONIC)", None, NUM),
        ("Terminal value at year N", None, NUM),
        ("PV of terminal value", None, NUM),
        ("Enterprise value", None, NUM),
        ("Equity before floor", None, NUM),
        ("Equity value", None, NUM),
        ("Value per share (reporting currency)", None, "#,##0.00"),
        ("Upside vs price (same currency only)", None, PCT),
    ]
    rr = {lab: out_row + i for i, (lab, _, _) in enumerate(outs)}
    B = lambda lab: f"B{rr[lab]}"
    formulas = {
        "PV of explicit cash flows": outs[0][1], "NOPAT in year N+1": outs[1][1],
        "Terminal FCFF (after reinvestment g ÷ RONIC)": f"={B('NOPAT in year N+1')}*(1-{ref['gT']}/{ref['ronic']})",
        "Terminal value at year N": f"={B('Terminal FCFF (after reinvestment g ÷ RONIC)')}/({ref['rT']}-{ref['gT']})",
        "PV of terminal value": f"={B('Terminal value at year N')}*{last}{R['Discount factor (end of year)']}*(1+{ref['rT']})^{'0.5' if half == '0.5' else '0'}",
        "Enterprise value": f"={B('PV of explicit cash flows')}+{B('PV of terminal value')}",
        "Equity before floor": f"={B('Enterprise value')}-{ref['debt']}+{ref['cash']}+{ref['inv']}-{ref['mi']}",
        "Equity value": f"=MAX(0,{B('Equity before floor')})",
        "Value per share (reporting currency)": f"={B('Equity value')}/{ref['shares']}",
        "Upside vs price (same currency only)": (f'=IF(AND({B("Equity before floor")}>=0,{ref["price"]}>0),{B("Value per share (reporting currency)")}/{ref["price"]}-1,"")'
             if inp.get("currency") == inp.get("price_currency") else None),
    }
    for lab, _, fmt in outs:
        m.cell(rr[lab], 1, lab).font = BOLD if lab in ("Enterprise value", "Equity value", "Value per share (reporting currency)") else Font()
        cell = m.cell(rr[lab], 2, formulas[lab])
        cell.number_format = fmt
    if inp.get("currency") != inp.get("price_currency"):
        m.cell(rr["Upside vs price (same currency only)"] + 1, 1,
               f"Note: financials are in {inp.get('currency')} but the shares trade in {inp.get('price_currency')} — convert before comparing.")
    m.column_dimensions["A"].width = 44
    for y in range(0, N + F + 2):
        m.column_dimensions[get_column_letter(2 + y)].width = 14
    for sheet in (ws, m):
        sheet.freeze_panes = "B4" if sheet is m else None
    m["A2"] = "Same model as the terminal's DCF screen; the numbers recalculate when Inputs change."
    m["A2"].alignment = Alignment(wrap_text=False)
    detail = wb.create_sheet("Cash flow evidence")
    detail.append(["Historical cash-flow evidence (reporting currency)", "Amount"])
    cf = inp.get("cashflow_evidence") or {}
    for key in ("as_of", "status", "source", "nopat", "capex", "dna", "working_capital_investment", "reinvestment", "observed_fcff", "cfo", "sbc", "cash_after_capex_and_sbc", "working_capital_basis", "note"):
        detail.append([key.replace("_", " "), cf.get(key)])
    detail.column_dimensions["A"].width = 42
    detail.column_dimensions["B"].width = 100
    key_cells = {"raw_equity": f"Model!B{rr['Equity before floor']}", "per_share": f"Model!B{rr['Value per share (reporting currency)']}", "ev": f"Model!B{rr['Enterprise value']}"}
    return wb, key_cells


def build(inp, val, report=None):
    """Write live FCFF formulas and a field-complete snapshot of the calculated report."""
    model = val.get("model", "fcff")
    if model == "fcff":
        assumptions = val["assumptions"]
        if not (1 <= int(assumptions["years"]) <= 30 and 0 <= int(assumptions.get("fade_years") or 0) <= 40):
            raise ValueError("Unsupported projection horizon")
        wb, cells = _fcff_workbook(inp, val)
        # Imported evidence and inputs are values. Only Model contains generated formulas.
        capm_active = (val.get("wacc") or {}).get("ke_method") == "capm" and assumptions.get("beta_terminal") is not None
        for sheet in (wb["Inputs"], wb["Cash flow evidence"]):
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.data_type == "f" and not (sheet.title == "Inputs" and sheet.cell(cell.row, 1).value in ("WACC today", "WACC in stable growth") and cell.value.startswith("=B") and capm_active):
                        cell.data_type = "s"
    else:
        from api.marketdata.equity_excel import equity_workbook
        if model not in ("ddm", "excess_return"):
            raise ValueError("Unsupported valuation model")
        wb, cells = equity_workbook(inp, val)

    def add_row(sheet, values):
        from openpyxl.cell import Cell
        row = []
        for value in values:
            cell = Cell(sheet, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
            row.append(cell)
        sheet.append(row)

    def details(sheet, path, value):
        if isinstance(value, dict) and value:
            for name, item in value.items():
                details(sheet, f"{path}.{name}" if path else name, item)
        elif isinstance(value, list) and value:
            for index, item in enumerate(value, 1):
                details(sheet, f"{path}[{index}]", item)
        else:
            add_row(sheet, [path, str(value) if isinstance(value, (dict, list)) else value])

    def section(title, data):
        sheet = wb.create_sheet(title)
        if isinstance(data, list) and data and all(isinstance(r, dict) and all(
                not isinstance(v, (list, dict)) for v in r.values()) for r in data):
            columns = list(dict.fromkeys(k for r in data for k in r))
            add_row(sheet, columns)
            for record in data:
                add_row(sheet, [record.get(k) for k in columns])
        else:
            add_row(sheet, ["Field", "Recorded value"])
            details(sheet, "", data)
        for cell in sheet[1]:
            cell.font, cell.fill = HEAD_FONT, HEAD
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = sheet.dimensions
        for col in sheet.columns:
            sheet.column_dimensions[col[0].column_letter].width = min(95, max(15, max(
                len(str(c.value or "")) for c in col) + 2))
        return sheet

    summary = section("Summary", {"Symbol": inp.get("symbol"), "Company": inp.get("name"),
        "Model": model, "Reporting currency": inp.get("currency"), "Price currency": inp.get("price_currency"),
        "Financials as of": inp.get("as_of"), "Price date": inp.get("price_date"),
        "Price": val.get("price"), "Value per share": val.get("per_share"), "Upside (fraction)": val.get("upside"),
        "Workbook basis": "Recorded valuation and research. Edit Inputs to recalculate Model." if cells else
                          "Recorded model assumptions, annual projections and valuation."})
    # Separate editable model results from the immutable terminal evidence below.
    summary["A10"] = "Live value per share (trading currency)"
    summary["A11"] = "Live upside / downside"
    summary["A12"] = "How to use"
    summary["B12"] = "Edit blue inputs. Model contains the forecast and terminal equations. Research sheets preserve the exported case."
    quoted = val.get("per_share")
    reporting = val.get("per_share_reporting_ccy")
    for amount in (quoted, reporting):
        if amount is not None and (type(amount) not in (int, float) or not math.isfinite(amount)):
            raise ValueError("Invalid valuation amount")
    summary["A13"], summary["B13"] = "Value per share at export", quoted
    summary["A14"] = "Trading units per model currency unit"
    same = model == "ddm" or inp.get("currency") == inp.get("price_currency")
    if "quote_factor" in val:
        factor = val["quote_factor"]
    elif same:
        factor = 1
    else:
        factor = quoted / reporting if reporting and quoted is not None else None
    if factor is not None and (type(factor) not in (int, float) or not math.isfinite(factor) or factor <= 0):
        raise ValueError("Invalid trading-unit conversion factor")
    summary["B14"] = factor
    summary["B14"].font = BLUE
    summary["B10"] = f'=IF(ISNUMBER(B14),{cells["per_share"]}*B14,"")'
    price_row = next(c.row for c in wb["Inputs"]["A"] if str(c.value).startswith(("Share price (","Quoted share price")))
    summary["B9"] = f"=Inputs!B{price_row}"
    summary["B11"] = '=IF(AND(ISNUMBER(B10),B9>0),B10/B9-1,"")'
    if "raw_equity" in cells:
        summary["B11"] = f'=IF(AND(ISNUMBER(B10),B9>0,{cells["raw_equity"]}>=0),B10/B9-1,"")'
    summary["B11"].number_format = PCT
    for address in ("B9","B10","B13"):
        summary[address].number_format = "#,##0.00"
    summary.column_dimensions["A"].width = 46
    summary.column_dimensions["B"].width = 85
    summary["B12"].alignment = Alignment(wrap_text=True)
    summary.row_dimensions[12].height = 34
    for sheet in wb:
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
    wb.move_sheet(summary, offset=-wb.index(summary))
    wb.active = 0
    from api.marketdata.equity_excel import terminal_sensitivity
    terminal_sensitivity(wb, inp, val)
    section("Source inputs", inp)
    for key, title in (("assumptions","Assumptions"), ("projection","Annual forecast"), ("wacc","Cost of capital"),
                       ("bridge","Equity bridge"), ("checks","Model checks")):
        if key in val:
            section(title, val[key])
    section("Valuation outputs", {k:v for k,v in val.items() if k not in {"assumptions","projection","wacc","bridge","checks"}})
    remainder = dict(report or {})
    for key in ("inputs","valuation"):
        remainder.pop(key, None)
    sensitivity = remainder.pop("sensitivity", None)
    if sensitivity:
        sheet = wb.create_sheet("Sensitivity")
        leftover = dict(sensitivity)
        grids = [
            ("WACC / terminal growth", "discount_rates", "terminal_growth", "per_share"),
            ("Target margin / growth", "target_margins", "growth_rates", "per_share_growth_margin"),
            ("Cost of equity / terminal ROE", "costs_of_equity", "terminal_roes", "per_share"),
            ("Cost of equity / stable dividend growth", "rows", "cols", "grid"),
        ]
        for label, y_key, x_key, grid_key in grids:
            if not all(k in leftover for k in (y_key, x_key, grid_key)):
                continue
            ys, xs, grid = (leftover.pop(k) for k in (y_key, x_key, grid_key))
            add_row(sheet, [label, *xs])
            for cell in sheet[sheet.max_row]:
                cell.font, cell.fill, cell.number_format = HEAD_FONT, HEAD, PCT
            for y, values in zip(ys, grid):
                add_row(sheet, [y, *values])
                sheet.cell(sheet.max_row, 1).number_format = PCT
            sheet.append([])
        for key, value in leftover.items():
            details(sheet, key, value)
        sheet.column_dimensions["A"].width = 42
        sheet.freeze_panes = "B2"
    from api.marketdata.valuation_research import research
    remainder.pop("valuation_research", None)
    research(inp, val, wb)
    for key,title in (("analyst_scenarios","Operating scenarios"),
                      ("expectations","Market expectations"), ("research_status","Research status"),
                      ("calculation_details","Calculation details"), ("outlook","Outlook"), ("ddm","Dividend model"),
                      ("scenario_lab","Scenario lab")):
        if key in remainder:
            section(title, remainder.pop(key))
    if remainder:
        section("Research detail", remainder)
    from api.marketdata.excel_cache import save_calculated
    from api.marketdata.valuation_layout import format_valuation
    format_valuation(wb)
    return save_calculated(wb), cells
