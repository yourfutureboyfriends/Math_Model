"""LBO checks against hand-computed figures (worked outside the model, not re-derived from its code).

Fixture A: 100 EBITDA bought at 10x, 500 of 8% bullet notes, no fees/tax/capex, cash builds, 5-year hold.
  Each year FCF = 100 - 40 = 60; cash at exit 300; net debt 200; equity 800 on 500 -> 1.6x,
  IRR = 1.6 ** (1/5) - 1 = 9.8561%.
Fixture B: same company, 500 TLB at SOFR 5% + 300bp (8%) on opening balances, 1% amortisation and a 100% sweep,
  2% transaction fee, 2.5% financing fee amortised over a 10-year tenor (1.25 a year, tax-deductible), 10 minimum cash,
  25% tax, 1% exit fee, 10% MIP on the gain.
  Year 1: interest 40, tax 0.25 x (100 - 40 - 1.25) = 14.6875, FCF 45.3125, TLB 454.6875 ... year 5 TLB 244.569225.
  Uses 1,000 + 20 + 12.5 + 10 = 1,042.5; sponsor equity 542.5. Exit equity 1,000 - 234.569225 - 10 = 755.430775,
  MIP 21.2930775, net 734.1376973 -> MOIC 1.353249, IRR 6.23694%.
"""
import copy

import pytest

from api.pe import lbo

A = dict(name="fixture A", currency="USD", revenue=500.0, ebitda=100.0, cash=0.0, debt=0.0, entry_multiple=10.0,
         transaction_fee_pct=0.0, financing_fee_pct=0.0, min_cash=0.0, rollover_equity=0.0, base_rate=0.05,
         tranches=[{"name": "Notes", "kind": "notes", "amount": 500.0, "floating": False, "coupon": 0.08,
                    "amort_pct": 0.0, "tenor": 10, "sweep": False}],
         revolver={"commitment": 0.0}, sweep_pct=1.0, interest_on="opening", years=5, revenue_growth=0.0,
         ebitda_margin=0.2, dna_pct=0.0, capex_pct=0.0, nwc_pct=0.0, tax_rate=0.0, interest_cap_pct=None, cases={},
         exit_year=5, exit_multiple=10.0, exit_fee_pct=0.0, mip_pct=0.0, hurdle_irr=0.2,
         covenants={"max_net_leverage": None, "step_down": 0.0, "min_interest_cover": 0.0})

B = dict(copy.deepcopy(A), name="fixture B", transaction_fee_pct=0.02, financing_fee_pct=0.025, min_cash=10.0,
         tax_rate=0.25, exit_fee_pct=0.01, mip_pct=0.10,
         tranches=[{"name": "TLB", "kind": "tlb", "amount": 500.0, "floating": True, "spread": 0.03, "floor": 0.0,
                    "amort_pct": 0.01, "tenor": 10, "sweep": True}])


def test_fixture_a_cash_build_and_returns():
    r = lbo.run(A)
    assert r["sponsor_equity"] == pytest.approx(500.0)
    assert [round(s["cash"], 6) for s in r["schedule"]] == [60.0, 120.0, 180.0, 240.0, 300.0]
    assert r["exit"]["ev"] == pytest.approx(1000.0) and r["exit"]["net_debt"] == pytest.approx(200.0)
    assert r["exit"]["equity_net"] == pytest.approx(800.0)
    assert r["returns"]["moic"] == pytest.approx(1.6)
    assert r["returns"]["sponsor_irr"] == pytest.approx(1.6 ** 0.2 - 1, abs=1e-8)
    assert r["returns"]["flows"] == [-500.0, 0.0, 0.0, 0.0, 0.0, pytest.approx(800.0)]


def test_fixture_b_sources_uses_and_debt_schedule():
    r = lbo.run(B)
    assert r["total_uses"] == pytest.approx(1042.5) and sum(r["sources"].values()) == pytest.approx(1042.5)
    assert r["sponsor_equity"] == pytest.approx(542.5)
    s = r["schedule"]
    assert [round(x["cash_interest"], 6) for x in s] == [40.0, 36.375, 32.5325, 28.45945, 24.142017]
    assert [round(x["tax"], 6) for x in s] == [14.6875, 15.59375, 16.554375, 17.572637, 18.651996]
    assert [round(x["balances"]["TLB"], 6) for x in s] == [454.6875, 406.65625, 355.743125, 301.775213, 244.569225]
    assert all(x["cash"] == pytest.approx(10.0) for x in s)              # the sweep keeps cash at the minimum


def test_fixture_b_exit_and_returns():
    r = lbo.run(B)
    e = r["exit"]
    assert e["net_debt"] == pytest.approx(234.569225, abs=1e-6)
    assert e["fees"] == pytest.approx(10.0) and e["equity_gross"] == pytest.approx(755.430775, abs=1e-6)
    assert e["mip"] == pytest.approx(21.2930775, abs=1e-6) and e["equity_net"] == pytest.approx(734.1376973, abs=1e-6)
    assert r["returns"]["moic"] == pytest.approx(1.353249, abs=1e-6)
    assert r["returns"]["sponsor_irr"] == pytest.approx(0.0623694, abs=1e-6)
    # the value-creation bridge sums to the equity gain net of MIP
    assert r["bridge"]["total"] == pytest.approx(734.1376973 - 542.5, abs=1e-6)


def test_equity_wiped_out_is_floored_at_zero_and_explained():
    r = lbo.run(dict(copy.deepcopy(A), exit_multiple=1.5))            # exit EV 150 < net debt 200
    assert r["exit"]["equity_gross"] == 0.0 and r["exit"]["equity_shortfall"] == pytest.approx(50.0)
    assert r["returns"]["sponsor_proceeds"] == 0.0 and r["returns"]["moic"] == 0.0
    assert r["returns"]["sponsor_irr"] == -1.0 and "lose" in r["returns"]["irr_note"]
    assert r["returns"]["flows"][-1] == 0.0                              # the sponsor never pays in at exit
    assert any("wiped out" in w for w in r["warnings"])
    assert r["bridge"]["total"] == pytest.approx(0.0 - 500.0)


def test_invalid_assumptions_are_refused_with_a_reason():
    with pytest.raises(lbo.LboError, match="positive EBITDA"):
        lbo.run(dict(copy.deepcopy(A), ebitda=0.0))
    with pytest.raises(lbo.LboError, match="no equity cheque"):
        lbo.run(dict(copy.deepcopy(A), tranches=[dict(A["tranches"][0], amount=1200.0)]))


def test_irr_is_undefined_without_a_sign_change():
    assert lbo.irr([100.0, 10.0]) is None
    assert lbo.irr([-100.0, 0.0, 121.0]) == pytest.approx(0.10, abs=1e-9)   # timing: two years, not one


def test_fund_xirr_uses_actual_dates():
    from api.pe import fundmath
    # -100 then +121 731 days later (2020 is a leap year): (1.21) ** (365/731) - 1, not 10%
    r = fundmath.xirr([{"date": "2020-01-01", "amount": -100}, {"date": "2022-01-01", "amount": 121}])
    assert r == pytest.approx(1.21 ** (365 / 731) - 1, abs=1e-8)


def test_fund_multiples_and_nav_dated_irr():
    from api.pe import fundmath
    p = fundmath.performance([{"date": "2020-01-01", "amount": -100}, {"date": "2021-01-01", "amount": 30}],
                             nav=90, nav_date="2022-01-01")
    assert (p["paid_in"], p["distributed"]) == (100.0, 30.0)
    assert p["dpi"] == pytest.approx(0.3) and p["rvpi"] == pytest.approx(0.9) and p["tvpi"] == pytest.approx(1.2)
    r = p["irr"]                                    # NPV at the reported rate is ~0 on actual/365 timing
    npv = -100 + 30 / (1 + r) ** (366 / 365) + 90 / (1 + r) ** (731 / 365)
    assert abs(npv) < 1e-6 and 0.10 < r < 0.12
