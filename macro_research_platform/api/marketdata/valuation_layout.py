"""Presentation of the valuation and its recorded supporting schedules."""
import math
import re
from itertools import groupby

from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink

NAVY, TEAL, INK = "19334A", "086B66", "22374A"
NUM = '#,##0.00;(#,##0.00);0.00'
PCT = '0.0%;(0.0%);0.0%'
MILLIONS = '#,##0.0,,;(#,##0.0,,);0.0'
ACRONYMS = {x.lower(): x for x in "FCFF FCF EBIT EBITDA NOPAT ROIC RONIC DDM EPS WACC ERP CAPM ROE DPS FX SBC CFO CAGR PV GAAP".split()}
RATIOS = set("margin margin_now terminal_share growth_y1 discount discount_terminal tax_now tax_terminal weight_equity weight_debt probability terminal_wacc dividend_yield reinvestment_rate payout_now payout_terminal roe_now roe_terminal risk_free ronic upside growth margin_fraction anchor_weight wacc erp roe payout tax_rate discount_rate working_capital_ratio systematic_premium growth_gap".split())


def label(key):
    words = str(key).replace("_", " ").split()
    result = " ".join(ACRONYMS.get(w.lower(), w) for w in words)
    return result[:1].upper() + result[1:]


def numeric_format(key, value):
    if type(value) not in (float, int):
        return "General"
    if key in RATIOS or key.startswith(("prob_", "cost_of_", "implied_margin", "selected_margin")) or key.endswith(("_growth", "_premium", "_margin", "_yield", "_return", "_erp")):
        return PCT
    return '#,##0' if isinstance(value, int) else NUM


def band(sheet, row, width, colour=NAVY):
    for col in range(1, width + 1):
        c = sheet.cell(row, col)
        c.fill = PatternFill("solid", fgColor=colour)
        c.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    sheet.row_dimensions[row].height = 32


def put(sheet, row, col, value, key):
    cell = sheet.cell(row, col, value)
    if isinstance(value, str):
        cell.data_type = "s"
    cell.number_format = numeric_format(key, value)
    cell.alignment = Alignment(vertical="top", wrap_text=isinstance(value, str))
    cell.font = Font(name="Calibri", size=11, color=INK)
    if row % 2 == 0:
        cell.fill = PatternFill("solid", fgColor="F1F5F7")


def research_sheet(sheet):
    """Lay out repeated observations as tables and scalar assumptions as labelled sections."""
    original = list(sheet.values)
    if not original or original[0][:2] != ("Field", "Recorded value"):
        return
    sheet.delete_rows(1, sheet.max_row)
    sheet.auto_filter.ref = None
    sheet.append([sheet.title, "Recorded at export"])
    band(sheet, 1, 2)
    groups = []
    for path, value in original[1:]:
        path = str(path or "")
        record = re.fullmatch(r"(.*?)\[(\d+)\]\.([^.[\]]+)", path)
        if record:
            groups.append((("table", record[1]), record[2], record[3], value))
        else:
            head, _, leaf = path.rpartition(".")
            groups.append((("fields", head), None, leaf or "Value", value))
    widths = {1: 33, 2: 24}
    for (kind, head), entries in groupby(groups, key=lambda r: r[0]):
        records = list(entries)
        if head:
            sheet.append([label(head.replace(".", " / "))])
            sheet.cell(sheet.max_row, 1).data_type = "s"
            band(sheet, sheet.max_row, 2, TEAL)
        if kind == "table":
            headers = list(dict.fromkeys(k for _, _, k, _ in records))
            sheet.append([label(k) for k in headers])
            for cell in sheet[sheet.max_row]:
                cell.data_type = "s"
            band(sheet, sheet.max_row, len(headers))
            for _, group in groupby(records, key=lambda r: r[1]):
                row = sheet.max_row+1
                for _, _, k, value in group:
                    col = headers.index(k)+1
                    put(sheet,row,col,value,k)
                    widths[col] = max(widths.get(col,15), min(66,max(len(label(k))+3,len(str(value or ""))+2)))
        else:
            for _, _, k, value in records:
                row = sheet.max_row+1
                put(sheet,row,1,label(k),k)
                put(sheet,row,2,value,k)
                widths[1] = max(widths[1], min(66,len(label(k))+3))
                if isinstance(value,str):
                    widths[2] = max(widths[2], min(78,len(value)+3))
    for col,width in widths.items():
        sheet.column_dimensions[get_column_letter(col)].width = width
    for row in sheet:
        if sheet.row_dimensions[row[0].row].height is None:
            lines = max((math.ceil(len(str(c.value))/max(8,widths.get(c.column,20)-5)) for c in row if isinstance(c.value,str)),default=1)
            sheet.row_dimensions[row[0].row].height = min(400, max(20, lines*17))
    sheet.freeze_panes = "B2"


def format_valuation(wb):
    summary, model, inputs = wb["Summary"], wb["Model"], wb["Inputs"]
    company, symbol = summary["B3"].value, summary["B2"].value
    currency, traded = summary["B5"].value, summary["B6"].value
    summary.auto_filter.ref = None
    summary["A1"], summary["B1"] = "Equity valuation", str(company or symbol)
    summary["B1"].data_type = "s"
    band(summary,1,2)
    summary["A9"] = f"Market price · {traded} / share"
    summary["A10"] = f"Model fair value · {traded} / share"
    summary["A13"] = f"Fair value at export · {traded} / share"
    summary["A14"] = f"Conversion · {traded} per model currency unit"
    for row in (9,10,11):
        band(summary,row,2,TEAL if row==10 else NAVY)
        summary.cell(row,2).font = Font(name="Calibri",size=16,color="FFFFFF",bold=True)
    summary.column_dimensions["C"].width = 3
    summary.column_dimensions["D"].width = 34
    summary.column_dimensions["E"].width = 58
    summary["D1"], summary["E1"] = "Workbook guide", "Purpose"
    for c in summary["D1:E1"][0]:
        c.font = Font(color="FFFFFF",bold=True)
        c.fill = PatternFill("solid",fgColor=NAVY)
    guide = {"Inputs":"Editable assumptions and discount rates","Model":"Annual forecast, terminal value and equity bridge",
             "Terminal sensitivity":"Live sensitivity to mature discount rate and growth",
             "Operating scenarios":"Recorded bear, base and bull cases", "Outlook":"Recorded price distribution by period",
             "Source inputs":"Source data and estimation basis","Research status":"Eligibility and limitations"}
    for i,(name,description) in enumerate(((n,d) for n,d in guide.items() if n in wb),3):
        c = summary.cell(i,4,name)
        c.hyperlink = Hyperlink(ref=c.coordinate,location=f"'{name}'!A1",display=name)
        c.font = Font(color=TEAL,underline="single")
        summary.cell(i,5,description)
    for sheet in wb:
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.sheet_properties.tabColor = TEAL if sheet.title in ("Summary","Inputs","Model","Terminal sensitivity") else "8295A3"
        if sheet not in (summary,model,inputs):
            research_sheet(sheet)
    annual = wb["Annual forecast"]
    for col in range(1,annual.max_column+1):
        key = str(annual.cell(1,col).value)
        annual.cell(1,col).value = label(key)
        annual.cell(1,col).data_type = "s"
        annual.column_dimensions[get_column_letter(col)].width = max(14,min(35,len(label(key))+4))
        for row in range(2,annual.max_row+1):
            c=annual.cell(row,col)
            c.number_format = numeric_format(key,c.value)
    band(annual,1,annual.max_column)
    if summary["B4"].value == "fcff":
        model["A1"] = f"{symbol} | Discounted cash flow"
        model["A1"].data_type = "s"
        model["A2"] = f"Amounts in {currency} millions except per-share data, rates and factors."
        model.merge_cells("A2:H2")
        model.column_dimensions["A"].width = 50
        labels = {model.cell(r,1).value:r for r in range(1,model.max_row+1)}
        for name in ("Revenue","EBIT","NOPAT","Reinvestment","FCFF","PV of FCFF","Enterprise value","Equity before floor","Equity value","PV of explicit cash flows","NOPAT in year N+1","PV of terminal value","Terminal value at year N","Terminal FCFF (after reinvestment g ÷ RONIC)"):
            if name in labels:
                for c in model[labels[name]][1:]:
                    if c.value is not None:
                        c.number_format = MILLIONS
        for name in ("Year","FCFF","Enterprise value","Equity value","Value per share (reporting currency)"):
            if name in labels:
                band(model,labels[name],model.max_column if name in ("Year","FCFF") else 2,TEAL if name=="FCFF" else NAVY)
        model.freeze_panes="C4"
        model.print_title_cols="A:B"
        model.page_setup.fitToWidth=3
        chart=LineChart()
        chart.title="Projected free cash flow"
        chart.y_axis.title=f"{currency} millions"
        chart.y_axis.numFmt='#,##0,,'
        chart.x_axis.title="Forecast year"
        chart.add_data(Reference(model,min_col=3,max_col=model.max_column,min_row=labels["FCFF"],max_row=labels["FCFF"]),from_rows=True)
        chart.set_categories(Reference(model,min_col=3,max_col=model.max_column,min_row=labels["Year"],max_row=labels["Year"]))
        chart.legend=None
        chart.height,chart.width=7,16
        summary.add_chart(chart,"A17")
    inputs.column_dimensions["A"].width=53
    inputs.freeze_panes="B4" if summary["B4"].value=="fcff" else "B2"
    for row in inputs:
        a=row[0]
        if isinstance(a.value,str) and len(a.value)>64 and row[1].value is None:
            inputs.merge_cells(start_row=a.row,start_column=1,end_row=a.row,end_column=3)
            a.alignment=Alignment(wrap_text=True,vertical="center")
            inputs.row_dimensions[a.row].height=18*math.ceil(len(a.value)/65)
        for c in row[1:]:
            if c.value is not None and c.font.color and c.font.color.type=="rgb" and c.font.color.rgb[-6:] in ("2253A2","1F4E9E"):
                c.fill=PatternFill("solid",fgColor="E3F0FF")
