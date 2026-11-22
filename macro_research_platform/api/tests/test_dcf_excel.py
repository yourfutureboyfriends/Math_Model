"""The Excel export must compute the same value as the terminal's DCF. openpyxl doesn't
calculate formulas, so a tiny evaluator recalculates the workbook here."""
import io
import re

import pytest
from openpyxl import load_workbook

from api.tests.test_markets_functions import _inp


def _ifs(f):
    """IF(c,a,b) → ((a) if (c) else (b)), splitting the arguments at top-level commas (brackets may nest)."""
    while (i := f.find("IF(")) >= 0:
        depth, args, start, j = 0, [], i + 3, i + 3
        while True:
            ch = f[j]
            if ch == "(":
                depth += 1
            elif ch == ")":
                if depth == 0:
                    args.append(f[start:j])
                    break
                depth -= 1
            elif ch == "," and depth == 0:
                args.append(f[start:j]); start = j + 1
            j += 1
        c, x, y = (_ifs(a) for a in args)
        f = f[:i] + f"(({x}) if ({c}) else ({y}))" + f[j + 1:]
    return f


def _evaluate(wb, ref):
    cache = {}

    def cell(sheet, addr):
        key = (sheet, addr)
        if key in cache:
            return cache[key]
        v = wb[sheet][addr].value
        if isinstance(v, str) and v.startswith("="):
            v = expr(sheet, v[1:])
        cache[key] = v
        return v

    def expr(sheet, f):
        f = f.replace("$", "")
        f = re.sub(r"(?<![<>=])=(?!=)", "==", f)
        def rng(m):                                             # SUM(C15:L15) → row range
            c1, r1, c2, r2 = m.group(1), m.group(2), m.group(3), m.group(4)
            from openpyxl.utils import column_index_from_string as ci, get_column_letter as gl
            vals = [f"__c('{sheet}','{gl(k)}{r}')" for r in range(int(r1), int(r2)+1) for k in range(ci(c1), ci(c2) + 1)]
            return "[" + ",".join(vals) + "]"
        f = re.sub(r"SUM\(([A-Z]+)(\d+):([A-Z]+)(\d+)\)", lambda m: "sum(" + rng(m) + ")", f)
        f = _ifs(f)
        f = f.replace("MAX(", "max(").replace("^", "**")
        f = re.sub(r"(Inputs|Model)!\$?([A-Z]+)\$?(\d+)", r"__c('\1','\2\3')", f)
        f = re.sub(r"(?<![A-Za-z_'])([A-Z]{1,2})(\d+)(?![\d'])", lambda m: f"__c('{sheet}','{m.group(1)}{m.group(2)}')", f)
        return eval(f, {"__builtins__": {}, "__c": cell, "sum": sum, "max": max, "AND": lambda *xs: all(xs), "INT": int, "ISNUMBER": lambda x: isinstance(x, (int,float))})

    sheet, addr = ref.split("!")
    return cell(sheet, addr)


@pytest.mark.parametrize("kw", [dict(years=10), dict(years=5, mid_year=False), dict(years=25, growth=0.15),
                                dict(years=10, target_margin=0.30, include_leases=True),
                                dict(method="two_stage", years=10), dict(method="two_stage", years=25, growth=0.15),
                                dict(method="three_stage", fade_years=12, growth=0.25)])
def test_excel_matches_model(kw):
    from api.marketdata import dcf, dcf_excel
    inp = _inp(leases=150.0, growth_y1=0.12, investments=80.0)
    v = dcf.value(inp, erp=0.05, **kw)
    data, keys = dcf_excel.build(inp, v)
    wb = load_workbook(io.BytesIO(data))
    assert _evaluate(wb, keys["ev"]) == pytest.approx(v["enterprise_value"], rel=1e-9)
    assert _evaluate(wb, keys["per_share"]) == pytest.approx(v["per_share"], rel=1e-9)


def test_cross_currency_floor_preserves_conversion_and_literal_company_name(monkeypatch):
    from api.marketdata import dcf, dcf_excel
    monkeypatch.setattr(dcf, "to_usd", lambda amount, currency: amount * {"GBP": 1.25, "USD": 1}[currency])
    inp = _inp(currency="GBP", price_currency="USD", debt=100000, name="=Company")
    valuation = dcf.value(inp, discount=0.10)
    assert valuation["equity_negative"]
    data, _ = dcf_excel.build(inp, valuation, {"research": {"=Group": {"field": "observation"}}})
    summary = load_workbook(io.BytesIO(data))["Summary"]
    assert summary["B1"].data_type == "s"
    assert summary["B14"].value == pytest.approx(1.25)
    cached = load_workbook(io.BytesIO(data), data_only=True)["Summary"]
    assert cached["B10"].value == 0
    assert cached["B11"].value in (None, "")


def test_displayed_forecast_validation_and_unarchived_reconciliation():
    from api.marketdata import dcf, dcf_excel, valuation_export
    inp = _inp()
    val = dcf.value(inp)
    report = {"inputs": inp, "valuation": val}
    assert "no server archive" in valuation_export.validate(report, inp["symbol"])
    data, _ = dcf_excel.build(inp, val)
    valuation_export.check_unarchived_value(data, val)
    with pytest.raises(ValueError, match="fair value differs"):
        valuation_export.check_unarchived_value(data, {**val, "per_share": val["per_share"] + 1})
    with pytest.raises(ValueError, match="horizon"):
        valuation_export.validate({**report, "valuation": {**val, "projection": []}}, inp["symbol"])


def test_fund_is_rejected_before_company_forecasting(monkeypatch):
    from api.marketdata import dcf
    monkeypatch.setattr(dcf, "_info", lambda symbol: {"quoteType": "ETF"})
    with pytest.raises(dcf.NotFound, match="ETF"):
        dcf.inputs("SPY")


@pytest.mark.parametrize("quote, price, expected_factor", [("GBp", 5000, 100), ("USD", 125, 2.5)])
def test_pence_and_depositary_quote_units_use_captured_market_cap(quote, price, expected_factor):
    from api.marketdata import dcf
    # 100 ordinary shares, £50 each. The USD line represents two ordinary shares at $1.25/£.
    market_cap = 5000 if quote == "GBp" else 6250
    inp = _inp(currency="GBP", price_currency=quote, price=price, market_cap=market_cap,
               snapshot_fx={"GBP": 1.25, "GBp": 1.25, "USD": 1.0})
    val = dcf.value(inp, discount=0.1)
    assert val["quote_factor"] == pytest.approx(expected_factor)
    assert val["per_share"] == pytest.approx(val["per_share_reporting_ccy"] * expected_factor)
    inp["snapshot_fx"] = {}
    with pytest.raises(dcf.NotFound, match="capitalisation unavailable"):
        dcf.value(inp, discount=0.1)
