"""Futures in the Quant Lab (api/quant/futures.py): symbols and LEAN names, roll correction, the engine's treatment, and
the QuantConnect-style add_future."""
import numpy as np
import pandas as pd
import pytest

from api.quant import codelab, futures as F, qcalgo


def test_symbols_and_lean_names():
    assert F.yahoo("ES") == F.yahoo("es=f") == F.yahoo("SP500EMini") == F.yahoo("Futures.Indices.SP_500_E_MINI") == "ES=F"
    assert qcalgo.Futures.Financials.Y_10_TREASURY_NOTE == "ZN" and qcalgo.Futures.Energy.CRUDE_OIL_WTI == "CL"
    assert F.is_future("ES=F") and F.is_future("6E=F") and not F.is_future("XX=F") and not F.is_future("EURUSD=X")
    with pytest.raises(ValueError, match="Unknown future"):
        F.yahoo("NOPE")


def test_roll_jumps_inside_the_window_are_replaced_by_the_reference():
    idx = pd.bdate_range("2024-01-01", periods=400)
    rng = np.random.default_rng(0)
    spot = pd.Series(rng.normal(0, 0.01, len(idx)), index=idx)
    fut = spot + rng.normal(0, 0.001, len(idx))
    roll_day = idx[(idx.month == 3) & (idx.day >= 18)][0]           # inside March's window
    other_day = idx[(idx.month == 2) & (idx.day == 14)][0]          # outside any quarterly window
    fut[roll_day] += 0.02
    fut[other_day] += 0.02
    out, n = F.roll_corrected(fut, spot, F.CONTRACTS["ES"].roll_months)
    assert out[roll_day] == pytest.approx(spot[roll_day]) and out[other_day] == pytest.approx(fut[other_day])
    assert n == 1
    same, n0 = F.roll_corrected(fut, None, F.CONTRACTS["CL"].roll_months)
    assert n0 == 0 and same.equals(fut)


def test_static_header_reads_add_future():
    code = """
class A(QCAlgorithm):
    def initialize(self):
        self.set_start_date(2021, 1, 4)
        self.es = self.add_future(Futures.Indices.SP_500_E_MINI)
        self.add_future("ZN")
        self.add_future("NOPE")
"""
    h = qcalgo.static_header(code)
    assert h["universe"] == ["ES=F", "ZN=F"]
    levels = {(r["level"], r.get("call", r.get("name", ""))) for r in h["report"]}
    assert any(level == "unsupported" for level, _ in levels)
    assert sum(1 for r in h["report"] if r["level"] == "approximated" and "continuous front month" in r.get("message", "")) == 2


def _future_data(n=260):
    idx = pd.bdate_range("2022-01-03", periods=n)
    rng = np.random.default_rng(3)
    close = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0.0002, 0.01, (n, 2)), axis=0)), index=idx, columns=["ES=F", "AAA"])
    inst = {"ES=F": {"country": "FUT", "currency": "USD", "asset_class": "future", "margin": 0.06, "sec_fee": False},
            "AAA": {"country": "US", "currency": "USD", "asset_class": "equity", "sec_fee": False}}
    return codelab.Data(close, close.shift(1).fillna(close.iloc[0]), close * 1.002, close * 0.998,
                        pd.DataFrame(1e7, index=idx, columns=close.columns), instruments=inst)


def test_a_short_future_pays_no_stock_borrow():
    d = _future_data()
    w = pd.DataFrame(0.0, index=d.close.index, columns=d.close.columns)
    w["ES=F"] = -1.0
    res_f = codelab.backtest(w, d, {"capital": 1_000_000}, "2022-02-01")
    w2 = w.rename(columns={"ES=F": "AAA", "AAA": "ES=F"})[d.close.columns]
    res_s = codelab.backtest(w2, d, {"capital": 1_000_000}, "2022-02-01")
    assert float(np.nansum(res_f["borrow"])) == 0.0 and float(np.nansum(res_s["borrow"])) > 0.0


def test_add_future_in_an_algorithm_trades_the_continuous_contract():
    d = _future_data()
    code = """
class A(QCAlgorithm):
    def initialize(self):
        self.set_start_date(2022, 2, 1)
        self.es = self.add_future(Futures.Indices.SP_500_E_MINI)
        self.es.set_filter(0, 90)
    def on_data(self, data):
        if not self.portfolio.invested:
            self.set_holdings(self.es.mapped, 0.5)
"""
    st = codelab.load_strategy(code)
    res = codelab.backtest(None, d, {"capital": 100_000}, "2022-02-01", on_bar=st["on_bar"])
    algo = st["on_bar"].state["algo"]
    assert str(algo.es.mapped) in ("ES=F", "ES=F ") or getattr(algo.es.mapped, "value", None) == "ES=F"
    assert res["nav"].dropna().iloc[-1] != pytest.approx(res["nav"].dropna().iloc[0])      # it traded


def test_orders_and_holdings_are_in_contracts():
    d = _future_data()
    d.contract_value = (d.close * 0 + 1) * 250_000.0                 # one contract = $250k throughout
    d.contract_value["AAA"] = np.nan
    d.contract_value = d.contract_value[["ES=F"]]
    code = """
class A(QCAlgorithm):
    def initialize(self):
        self.set_start_date(2022, 2, 1)
        self.es = self.add_future("ES")
        self.seen = []
    def on_data(self, data):
        if not self.portfolio.invested:
            self.market_order(self.es.mapped, 3)
        else:
            h = self.portfolio[self.es.mapped]
            self.seen.append((h.quantity, h.price, self.calculate_order_quantity(self.es.mapped, 1.5)))
"""
    st = codelab.load_strategy(code)
    codelab.backtest(None, d, {"capital": 1_000_000}, "2022-02-01", on_bar=st["on_bar"])
    q, px, more = st["on_bar"].state["algo"].seen[0]
    # held contracts drift slightly as the collateralised level and the contract value diverge (documented, §116)
    assert q == pytest.approx(3.0, rel=0.01) and px == pytest.approx(250_000.0)
    assert more == 2.0          # 150% of ~$1m less LEAN's 0.25% buffer = 5 whole contracts; 3 held → 2 more
