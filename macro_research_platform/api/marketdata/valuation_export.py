"""Limits for displayed valuation reports before expanding them into workbook cells."""
import math
from io import BytesIO
from openpyxl import load_workbook
from api.workflows import model_archive

# Current company reports are 20–55 KiB, with at most 70 forecast years.
MAX_BYTES = 2 * 1024 * 1024


def validate(report, symbol):
    stack = [(report, 0)]
    count = 0
    while stack:
        value, depth = stack.pop()
        count += 1
        if count > 40000 or depth > 20:
            raise ValueError("Report exceeds supported size or nesting")
        if isinstance(value, dict):
            if len(value) > 256:
                raise ValueError("Too many fields in a report section")
            stack.extend((v, depth + 1) for v in value.values())
            if any(len(k) > 256 for k in value):
                raise ValueError("Report field name is too long")
        elif isinstance(value, list):
            if len(value) > 2000:
                raise ValueError("Too many entries in a report section")
            columns = {k for record in value if isinstance(record, dict) for k in record}
            if len(columns) > 256 or len(columns) * len(value) > 40000:
                raise ValueError("Report table dimensions exceed supported size")
            stack.extend((v, depth + 1) for v in value)
        elif isinstance(value, str) and len(value) > 32767:
            raise ValueError("Text exceeds the Excel cell limit")
        elif type(value) is float and not math.isfinite(value):
            raise ValueError("Report contains a non-finite number")
    inputs, val = report['inputs'], report['valuation']
    if not isinstance(inputs, dict) or not isinstance(val, dict) or str(inputs.get('symbol')).upper() != symbol.upper():
        raise ValueError("Report must match the requested security")
    model = val.get('model')
    if model not in ('fcff','ddm','excess_return') or report.get('model', model) != model:
        raise ValueError("Inconsistent valuation model")
    a = val['assumptions']
    years = a['years']
    fade = a.get('fade_years', 0) if model == 'fcff' else 0
    if type(years) is not int or not 1 <= years <= 30 or type(fade) is not int or not 0 <= fade <= 40:
        raise ValueError("Unsupported forecast horizon")
    projection = val['projection']
    if not isinstance(projection, list) or len(projection) != years + fade:
        raise ValueError("Projection does not match forecast horizon")
    if any(not isinstance(row, dict) or row.get("year") != year for year, row in enumerate(projection, 1)):
        raise ValueError("Invalid annual forecast sequence")
    rate_field = {"fcff": "discount_terminal", "ddm": "cost_of_equity_terminal", "excess_return": "cost_of_equity"}[model]
    growth, rate = a["terminal_growth"], a[rate_field]
    if any(type(n) not in (int, float) for n in (growth, rate)) or rate <= growth:
        raise ValueError("Terminal discount rate must exceed perpetual growth")
    sensitivity = report.get("sensitivity") or {}
    for ys, xs, grid in (("discount_rates", "terminal_growth", "per_share"),
                         ("target_margins", "growth_rates", "per_share_growth_margin"),
                         ("costs_of_equity", "terminal_roes", "per_share"), ("rows", "cols", "grid")):
        if ys in sensitivity and xs in sensitivity and grid in sensitivity:
            rows, cols, matrix = (sensitivity[k] for k in (ys, xs, grid))
            if not all(isinstance(item, list) for item in (rows, cols, matrix)) or len(rows) != len(matrix) or any(
                not isinstance(row, list) or len(row) != len(cols) for row in matrix
            ):
                raise ValueError("Sensitivity grid does not match its axes")
    archive = val.get('_model_archive') or {}
    rid = archive.get('id')
    if rid is None:
        return "Displayed snapshot; no server archive verification"
    recorded = model_archive.read_record(rid)
    if recorded['inputs'] != inputs or any(
        k not in val or val[k] != v for k, v in recorded['result'].items()
    ):
        raise ValueError("Displayed figures differ from recorded valuation; recalculate and export again")
    # Use the authoritative core, including when older records lack newer optional fields.
    report['inputs'] = recorded['inputs']
    report['valuation'] = recorded['result']
    return "Core valuation verified against server record " + rid + ". Research sections are displayed snapshots."

def check_unarchived_value(data, valuation):
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        calculated = workbook["Summary"]["B10"].value
        recorded = valuation.get("per_share")
        if calculated in ("", None) and recorded is None:
            return
        if type(calculated) not in (int, float) or type(recorded) not in (int, float) or not math.isclose(
            calculated, recorded, abs_tol=1e-6, rel_tol=1e-8
        ):
            raise ValueError("Workbook fair value differs from the displayed result; recalculate before exporting")
    finally:
        workbook.close()
