"""Research notebook (QuantConnect's QuantBook) in the strategy sandbox (§118)."""
import numpy as np
import pandas as pd
import pytest

from api.quant import codelab, codeserver, sandbox


def test_tickers_and_resolution_are_read_without_running():
    need = sandbox.notebook_tickers(['qb = QuantBook()\nspy = qb.add_equity("spy").symbol',
                                     'qb.add_crypto("BTCUSD")\nqb.add_future(Futures.Indices.SP_500_E_MINI)',
                                     'qb.add_forex("EURUSD")'])
    assert need == {"tickers": ["SPY", "BTC-USD", "ES=F", "EURUSD=X"], "resolution": "daily"}
    assert sandbox.notebook_tickers(['qb.add_equity("SPY", Resolution.HOUR)'])["resolution"] == "hour"
    with pytest.raises(sandbox.SandboxError, match="literal ticker"):
        sandbox.notebook_tickers(['t = "SPY"\nqb.add_equity(t)'])


def _fake_data(tickers, start, *a, **k):
    idx = pd.bdate_range("2024-01-01", periods=300)
    rng = np.random.default_rng(1)
    close = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.01, (len(idx), len(tickers))), axis=0)), index=idx, columns=tickers)
    return codelab.Data(close, close, close * 1.01, close * 0.99, pd.DataFrame(1e6, index=idx, columns=tickers),
                        instruments={t: {"country": "US", "currency": "USD", "asset_class": "etf"} for t in tickers})


def test_cells_run_in_the_sandbox_with_outputs_values_charts_and_errors(monkeypatch):
    monkeypatch.setattr(codeserver, "load_data", _fake_data)
    cells = ['from AlgorithmImports import *\nqb = QuantBook()\nspy = qb.add_equity("SPY").symbol\nprint("hello")',
             'h = qb.history(spy, 20)\nh["close"].shape',
             'qb.chart("close", h.loc["SPY"]["close"])\nh.loc["SPY"].tail(3)',
             'undefined + 1',
             'print("never")']
    out = sandbox.notebook_run(cells)
    c = out["cells"]
    assert c[0]["stdout"].strip() == "hello" and c[0]["error"] is None
    assert c[1]["value"] == {"kind": "text", "text": "(20,)"}
    assert c[2]["value"]["kind"] == "table" and c[2]["value"]["shape"] == [3, 5] and c[2]["charts"][0]["name"] == "close"
    assert c[3]["error"].startswith("NameError") and "cell 4" in c[3]["error"]
    assert len(c) == 4                                                        # stops at the first error
    assert out["data"]["tickers"] == ["SPY"]


def test_unsafe_cells_are_refused_before_running():
    with pytest.raises(sandbox.SandboxError, match="Cell 2"):
        sandbox.notebook_run(['qb = QuantBook()\nqb.add_equity("SPY")', 'import os\nos.listdir("/")'])
    with pytest.raises(sandbox.SandboxError, match="Add a security"):
        sandbox.notebook_run(['1 + 1'])
