"""Dividend discount and excess-return workbooks. All amounts use the export's currency units."""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

PCT = "0.00%;(0.00%);–"
AMT = "#,##0.00;(#,##0.00);–"


def equity_workbook(inp, val):
    wb = Workbook()
    inputs = wb.active
    inputs.title = "Inputs"
    model = wb.create_sheet("Model")
    ddm = val["model"] == "ddm"
    payout = ddm and val["variant"] == "payout"
    a = val["assumptions"]
    n = int(a["years"])
    if not 1 <= n <= 30:
        raise ValueError("Invalid forecast horizon")
    inputs.append(["Driver", "Value", "Definition / units"])
    refs = {}

    def driver(key, label, value, fmt, description):
        if key != "pt" and value is not None and type(value) not in (int, float):
            raise ValueError(f"Invalid numeric driver: {label}")
        inputs.append([label, value, description])
        if isinstance(description, str):
            inputs.cell(inputs.max_row, 3).data_type = "s"
        cell = inputs.cell(inputs.max_row, 2)
        cell.number_format = fmt
        cell.font = Font(color="2253A2")
        refs[key] = f"Inputs!$B${cell.row}"
        return refs[key]

    price = driver("price", "Quoted share price", val.get("price"), AMT, inp.get("price_currency"))
    g = driver("g", "Stable growth", a["terminal_growth"], PCT, "Annual perpetual growth")
    ke = driver("ke", "Initial cost of equity", a["cost_of_equity"], PCT, "Annual nominal discount rate")
    if ddm:
        kt = driver("kt", "Mature cost of equity", a["cost_of_equity_terminal"], PCT, "Discount rate in perpetuity")
        growth = driver("growth", "Initial growth", a["growth"], PCT, "Annual earnings or dividend growth")
        hg = driver("hg", "High-growth years", a["high_years"], "0", f"Whole years from 0 to {n}")
        dps = driver("dps", "Base dividend per share", val["dps"], AMT, "Dividend in the model cash-flow currency")
    else:
        kt = ke
        bv = driver("bv", "Opening book equity", val["book_value"], AMT, inp.get("currency"))
        shares = driver("shares", "Shares outstanding", inp["shares"], "#,##0", "Shares used for the equity bridge")
    if not ddm or payout:
        p0 = driver("p0", "Current payout", a["payout_now"], PCT, "Dividends / earnings")
        rt = driver("rt", "Stable ROE", a["roe_terminal"], PCT, "Return on equity in perpetuity")
        pt = driver("pt", "Sustainable payout", f"=1-{g}/{rt}", PCT, "1 − stable growth / stable ROE")
        inputs.cell(inputs.max_row, 2).font = Font(color="222222")
    if not ddm:
        roe = driver("roe", "Initial ROE", a["roe_now"], PCT, "Return on opening book equity")

    model.append(["Dividend discount model" if ddm else "Excess-return valuation"])
    model.append(["Year", "Fade", "Growth" if ddm else "ROE", "Cost of equity", "Discount factor",
                  "Payout", "EPS" if ddm else "Opening book equity", "Dividend per share" if ddm else "Net income",
                  "Dividend per share" if ddm else "Excess earnings", "PV of distribution" if ddm else "PV of excess earnings"])
    for year in range(1, n + 1):
        r = year + 2
        prev = r - 1
        factor = "1" if year == 1 else f"E{prev}"
        if ddm:
            fade = f"=IF(A{r}<={hg},0,(A{r}-{hg})/({n}-{hg}))"
            eps = (f"={dps}/{p0}*(1+C{r})" if year == 1 else f"=G{prev}*(1+C{r})") if payout else None
            prev_dps = dps if year == 1 else f"H{prev}"
            row = [year, fade, f"={growth}+({g}-{growth})*B{r}", f"={ke}+({kt}-{ke})*B{r}",
                   f"={factor}/(1+D{r})", f"={p0}+({pt}-{p0})*B{r}" if payout else None, eps,
                   f"=G{r}*F{r}" if payout else f"={prev_dps}*(1+C{r})", f"=H{r}", f"=I{r}*E{r}"]
        else:
            opening = bv if year == 1 else f"G{prev}+H{prev}*(1-F{prev})"
            row = [year, f"=A{r}/{n}", f"={roe}+({rt}-{roe})*B{r}", f"={ke}", f"={factor}/(1+D{r})",
                   f"={p0}+({pt}-{p0})*B{r}", f"={opening}", f"=G{r}*C{r}", f"=(C{r}-D{r})*G{r}", f"=I{r}*E{r}"]
        model.append(row)
        for cell in model[r][1:]:
            cell.number_format = PCT if cell.column in (2,3,4,6) else "0.0000" if cell.column == 5 else AMT

    last = n + 2
    terminal = last + 3
    model.cell(terminal-1, 1, "Terminal value and equity bridge")
    next_cf = (f"G{last}*(1+{g})*{pt}" if payout else f"H{last}*(1+{g})") if ddm else f"({rt}-{ke})*(G{last}+H{last}*(1-F{last}))"
    checks = [f"{kt}>{g}"]
    if not ddm or payout:
        checks.append(f"{rt}>{g}")
    if ddm:
        checks.extend([f"{hg}>=0", f"{hg}<={n}",f"INT({hg})={hg}"])
    for i,(label, formula) in enumerate([
        ("Year N+1 dividend per share" if ddm else "Year N+1 excess earnings", f"={next_cf}"),
        ("Terminal value", f'=IF(AND({",".join(checks)}),B{terminal}/({kt}-{g}),NA())'),
        ("Present value of terminal value", f"=B{terminal+1}*E{last}"),
        ("Present value of explicit years", f"=SUM(J3:J{last})"),
        ("Value per share" if ddm else "Equity value", f"=B{terminal+2}+B{terminal+3}" if ddm else f"=MAX(0,{bv}+B{terminal+2}+B{terminal+3})"),
        ("Value per share in model currency", f"=B{terminal+4}" if ddm else f"=B{terminal+4}/{shares}"),
    ]):
        model.cell(terminal+i, 1, label)
        model.cell(terminal+i, 2, formula).number_format = AMT
    for sheet, row in ((inputs,1),(model,2),(model,terminal-1)):
        for cell in sheet[row]:
            cell.fill = PatternFill("solid", fgColor="183551")
            cell.font = Font(bold=True, color="FFFFFF")
    for i in range(1,11):
        model.column_dimensions[get_column_letter(i)].width = 32 if i==1 else 22
    inputs.column_dimensions["A"].width = 33
    inputs.column_dimensions["B"].width = 19
    inputs.column_dimensions["C"].width = 48
    model.freeze_panes = "B3"
    return wb, {"per_share": f"Model!B{terminal+5}"}


def terminal_sensitivity(wb, inp, val):
    """Reprice the terminal block at fixed explicit-period forecasts and discount factors."""
    ws = wb.create_sheet("Terminal sensitivity", 3)
    model, inputs = wb["Model"], wb["Inputs"]
    def field(sheet, label):
        cell = next(cell for cell in sheet["A"] if cell.value == label)
        return f"{sheet.title}!$B${cell.row}"

    kind = val.get("model", "fcff")
    a = val["assumptions"]
    n = int(a["years"])
    if kind == "fcff":
        growth = field(inputs, "Terminal growth")
        rate = field(inputs, "WACC in stable growth")
        explicit = field(model, "PV of explicit cash flows")
        next_nopat = field(model, "NOPAT in year N+1")
        ronic = field(inputs, "Return on new capital (terminal)")
        last = get_column_letter(2+n+(int(a.get("fade_years") or 0) if a.get("method")=="three_stage" else 0))
        df_row = next(cell.row for cell in model["A"] if cell.value=="Discount factor (end of year)")
        df = f"Model!${last}${df_row}"
        debt = field(inputs, "Debt incl. leases" if a.get("include_leases") else "Debt")
        cash, inv, minority, shares = (field(inputs, label) for label in (
            "Cash & short-term investments","Stakes in other companies","Minority interest","Shares used in valuation"))
    else:
        growth = field(inputs, "Stable growth")
        rate = field(inputs, "Mature cost of equity" if kind=="ddm" else "Initial cost of equity")
        explicit = field(model, "Present value of explicit years")
        last = n+2
        df = f"Model!$E${last}"
    ws.append(["Terminal sensitivity · value per share in model currency"])
    ws.append(["Rows vary the mature discount rate. Columns vary perpetual growth. Explicit forecasts and their PV stay fixed."])
    ws.append(["Step sizes", 0.005, 0.0025])
    ws["B3"].font = ws["C3"].font = Font(color="2253A2")
    ws["B3"].number_format = ws["C3"].number_format = PCT
    ws.append(["Rate / growth"]+[f"={growth}+({i})*$C$3" for i in range(-2,3)])
    for i in range(5):
        row = 5+i
        ws.cell(row,1,f"={rate}+({i-2})*$B$3").number_format = PCT
        k = f"$A{row}"
        for col in range(2,7):
            g = f"{get_column_letter(col)}$4"
            if kind == "fcff":
                cashflow = f"({next_nopat}/(1+{growth}))*(1+{g})*(1-{g}/{ronic})"
                multiple = f"*(1+{k})^0.5" if a.get("mid_year",True) else ""
                value = f"MAX(0,{explicit}+({cashflow})/({k}-{g})*{df}{multiple}-{debt}+{cash}+{inv}-{minority})/{shares}"
            elif kind == "ddm":
                cashflow = f"Model!$H${last}*(1+{g})"
                if val["variant"]=="payout":
                    rt = field(inputs, "Stable ROE")
                    cashflow = f"Model!$G${last}*(1+{g})*(1-{g}/{rt})"
                value = f"{explicit}+({cashflow})/({k}-{g})*{df}"
            else:
                closing_book = f"(Model!$G${last}+Model!$H${last}*(1-Model!$F${last}))"
                bv, rt, shares = (field(inputs,label) for label in ("Opening book equity","Stable ROE","Shares outstanding"))
                value = f"MAX(0,{bv}+{explicit}+({rt}-{k})*{closing_book}/({k}-{g})*{df})/{shares}"
            ws.cell(row,col,f'=IF({k}>{g},{value},"")').number_format = AMT
    ws["D7"].font = Font(bold=True,color="006548")
    for cell in list(ws[4]):
        cell.number_format = PCT
        cell.font = Font(bold=True,color="FFFFFF")
        cell.fill = PatternFill("solid",fgColor="183551")
    ws.column_dimensions["A"].width = 28
    for col in "BCDEF":
        ws.column_dimensions[col].width = 15
    ws.merge_cells("A1:F1")
    ws.merge_cells("A2:F2")
    ws.freeze_panes = "B5"
