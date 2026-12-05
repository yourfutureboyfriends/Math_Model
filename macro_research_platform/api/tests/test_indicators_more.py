"""More of LEAN's indicators in the QuantConnect layer (§127): each checked against an independent pandas / numpy
calculation of its standard definition, then used through its self.<helper>() in an algorithm."""
import math

import numpy as np
import pandas as pd
import pytest

from api.quant import codelab, qcalgo as Q

N = 160


@pytest.fixture(scope="module")
def ohlcv():
    rng = np.random.default_rng(7)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.012, N)))
    o = c * np.exp(rng.normal(0, 0.004, N))
    h = np.maximum(o, c) * (1 + rng.uniform(0.001, 0.01, N))
    lo = np.minimum(o, c) * (1 - rng.uniform(0.001, 0.01, N))
    v = rng.uniform(1e6, 3e6, N)
    idx = pd.bdate_range("2024-01-02", periods=N)
    return pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": v}, index=idx)


def _feed(ind, df, bars=False):
    """The indicator's value after each input (NaN while not ready)."""
    out = []
    for t, r in df.iterrows():
        x = Q.TradeBar("AAA", t, r.open, r.high, r.low, r.close, r.volume) if bars else r.close
        ind.update(t, x) if not bars else ind.update(x)
        out.append(ind.current.value if ind.is_ready else np.nan)
    return pd.Series(out, index=df.index)


def _ema_lean(x: pd.Series, n: int) -> pd.Series:
    """LEAN's EMA: NaN until n inputs, seeded with their simple average, then the usual recursion."""
    k, out, v = 2 / (n + 1), [], None
    for i, xi in enumerate(x):
        if np.isnan(xi):
            out.append(np.nan)
            continue
        if v is None:
            seen = x.iloc[: i + 1].dropna()
            if len(seen) < n:
                out.append(np.nan)
                continue
            v = seen.iloc[-n:].mean()
        else:
            v = k * xi + (1 - k) * v
        out.append(v)
    return pd.Series(out, index=x.index)


def _close(a, b, rel=1e-9):
    a = pd.Series(np.asarray(a, dtype=float))
    b = pd.Series(np.asarray(b, dtype=float))
    assert a.isna().equals(b.isna()), f"readiness differs: first ready {a.first_valid_index()} vs {b.first_valid_index()}"
    np.testing.assert_allclose(a.dropna().to_numpy(), b.dropna().to_numpy(), rtol=rel, atol=1e-9)


def test_window_value_indicators(ohlcv):
    c = ohlcv.close
    _close(_feed(Q.Sum(10), ohlcv), c.rolling(10).sum())
    _close(_feed(Q.MeanAbsoluteDeviation(10), ohlcv), c.rolling(10).apply(lambda w: np.mean(np.abs(w - w.mean())), raw=True)
           .where(lambda s: s.index >= c.index[9]))
    _close(_feed(Q.TriangularMovingAverage(10), ohlcv), c.rolling(5).mean().rolling(6).mean())
    _close(_feed(Q.TriangularMovingAverage(9), ohlcv), c.rolling(5).mean().rolling(5).mean())
    _close(_feed(Q.MidPoint(14), ohlcv), (c.rolling(14).max() + c.rolling(14).min()) / 2)
    _close(_feed(Q.RateOfChangeRatio(5), ohlcv), c / c.shift(5))
    _close(_feed(Q.DetrendedPriceOscillator(20), ohlcv), c.shift(11) - c.rolling(20).mean())
    lsma = c.rolling(14).apply(lambda w: np.polyval(np.polyfit(np.arange(14), w, 1), 13), raw=True)
    _close(_feed(Q.LeastSquaresMovingAverage(14), ohlcv), lsma)
    m, s = 0.85 * 8, 9 / 6
    w = np.exp(-((np.arange(9) - m) ** 2) / (2 * s * s))
    _close(_feed(Q.ArnaudLegouxMovingAverage(9), ohlcv), c.rolling(9).apply(lambda x: np.dot(w / w.sum(), x), raw=True))


def test_recursive_value_indicators(ohlcv):
    c = ohlcv.close
    # McGinley: SMA seed, then MD + (x − MD) / (N (x/MD)^4)
    md, out = None, []
    for i, x in enumerate(c):
        if i < 9:
            out.append(np.nan)
            continue
        md = c.iloc[:10].mean() if md is None else md + (x - md) / (10 * (x / md) ** 4)
        out.append(md)
    _close(_feed(Q.McGinleyDynamic(10), ohlcv), out)
    # T3 from six chained LEAN EMAs
    e = [c]
    for _ in range(6):
        e.append(_ema_lean(e[-1], 5))
    a = 0.7
    t3 = (-a ** 3) * e[6] + (3 * a ** 2 + 3 * a ** 3) * e[5] + (-6 * a ** 2 - 3 * a - 3 * a ** 3) * e[4] + \
         (1 + 3 * a + a ** 3 + 3 * a ** 2) * e[3]
    _close(_feed(Q.T3MovingAverage(5), ohlcv), t3)
    # TSI
    d = c.diff()
    num, den = _ema_lean(_ema_lean(d, 25), 13), _ema_lean(_ema_lean(d.abs(), 25), 13)
    tsi_ind = Q.TrueStrengthIndex()
    _close(_feed(tsi_ind, ohlcv), 100 * num / den)
    assert tsi_ind.signal.value == pytest.approx(_ema_lean(100 * num / den, 7).iloc[-1])
    # KST
    kst = sum((k + 1) * (100 * (c / c.shift(r) - 1)).rolling(m_).mean()
              for k, (r, m_) in enumerate([(10, 10), (15, 10), (20, 10), (30, 15)]))
    kst_ind = Q.KnowSureThing()
    _close(_feed(kst_ind, ohlcv), kst)
    assert kst_ind.signal_line.value == pytest.approx(kst.rolling(9).mean().iloc[-1])


def test_ratio_and_oscillator_value_indicators(ohlcv):
    c = ohlcv.close
    r = c.pct_change()
    _close(_feed(Q.SharpeRatio(20), ohlcv), r.rolling(20).mean() / r.rolling(20).std(ddof=0))
    down = r.rolling(20).apply(lambda w: np.sqrt(np.mean(np.minimum(w, 0) ** 2)), raw=True)
    _close(_feed(Q.SortinoRatio(20), ohlcv), r.rolling(20).mean() / down)
    rsi_ind = Q.RelativeStrengthIndex(14)
    rsi = _feed(rsi_ind, ohlcv)
    raw = 100 * (rsi - rsi.rolling(14).min()) / (rsi.rolling(14).max() - rsi.rolling(14).min())
    k = raw.rolling(3).mean()
    srsi = Q.StochasticRelativeStrengthIndex()
    _close(_feed(srsi, ohlcv), k.where(k.rolling(3).mean().notna()))
    assert srsi.d.value == pytest.approx(k.rolling(3).mean().iloc[-1])


def test_bar_indicators(ohlcv):
    o, h, lo, c, v = (ohlcv[k] for k in ("open", "high", "low", "close", "volume"))
    pc = c.shift(1)
    mfm = ((c - lo) - (h - c)) / (h - lo)
    ad = (mfm * v).cumsum()
    _close(_feed(Q.AccumulationDistribution(), ohlcv, True), ad)
    _close(_feed(Q.AccumulationDistributionOscillator(), ohlcv, True), _ema_lean(ad, 3) - _ema_lean(ad, 10))
    _close(_feed(Q.ChaikinMoneyFlow(20), ohlcv, True), (mfm * v).rolling(20).sum() / v.rolling(20).sum())
    _close(_feed(Q.BalanceOfPower(), ohlcv, True), (c - o) / (h - lo))
    _close(_feed(Q.MidPrice(10), ohlcv, True), (h.rolling(10).max() + lo.rolling(10).min()) / 2)
    bp, tr = c - np.minimum(lo, pc), np.maximum(h, pc) - np.minimum(lo, pc)
    avg = [bp.rolling(n).sum() / tr.rolling(n).sum() for n in (7, 14, 28)]
    _close(_feed(Q.UltimateOscillator(), ohlcv, True), 100 * (4 * avg[0] + 2 * avg[1] + avg[2]) / 7)
    tr0 = tr.fillna(h - lo)
    chop = 100 * np.log10(tr0.rolling(14).sum() / (h.rolling(14).max() - lo.rolling(14).min())) / math.log10(14)
    _close(_feed(Q.ChoppinessIndex(14), ohlcv, True), chop)
    trv = pd.concat([h - lo, (h - pc).abs(), (lo - pc).abs()], axis=1).max(axis=1, skipna=False)
    vp = (h - lo.shift(1)).abs().rolling(14).sum() / trv.rolling(14).sum()
    vm = (lo - h.shift(1)).abs().rolling(14).sum() / trv.rolling(14).sum()
    vtx = Q.VortexIndicator(14)
    _close(_feed(vtx, ohlcv, True), vp - vm)
    assert vtx.plus_vortex.value == pytest.approx(vp.iloc[-1]) and vtx.minus_vortex.value == pytest.approx(vm.iloc[-1])
    mp = (h + lo) / 2
    _close(_feed(Q.AwesomeOscillator(), ohlcv, True), mp.rolling(5).mean() - mp.rolling(34).mean())
    _close(_feed(Q.EaseOfMovementValue(5), ohlcv, True), (mp.diff() / ((v / 1e4) / (h - lo))).rolling(5).mean())
    _close(_feed(Q.ForceIndex(13), ohlcv, True), _ema_lean((c - pc) * v, 13))


def test_adxr_and_fisher(ohlcv):
    adx = _feed(Q.AverageDirectionalIndex(14), ohlcv, True)
    _close(_feed(Q.AverageDirectionalMovementIndexRating(14), ohlcv, True), (adx + adx.shift(13)) / 2)
    mp = (ohlcv.high + ohlcv.low) / 2
    hi, lo = mp.rolling(10, min_periods=1).max(), mp.rolling(10, min_periods=1).min()
    v = f = 0.0
    out = []
    for i in range(N):
        x = 0.66 * ((mp.iloc[i] - lo.iloc[i]) / (hi.iloc[i] - lo.iloc[i]) - 0.5) + 0.67 * v if hi.iloc[i] > lo.iloc[i] else 0.67 * v
        v = min(max(x, -0.999), 0.999)
        f = 0.5 * math.log((1 + v) / (1 - v)) + 0.5 * f
        out.append(f if i >= 9 else np.nan)
    _close(_feed(Q.FisherTransform(10), ohlcv, True), out)


def test_helpers_in_an_algorithm_match_the_classes(ohlcv):
    close = ohlcv[["close"]].rename(columns={"close": "AAA"})
    d = codelab.Data(close, ohlcv[["open"]].set_axis(["AAA"], axis=1), ohlcv[["high"]].set_axis(["AAA"], axis=1),
                     ohlcv[["low"]].set_axis(["AAA"], axis=1), ohlcv[["volume"]].set_axis(["AAA"], axis=1),
                     instruments={"AAA": {"country": "US", "currency": "USD", "asset_class": "equity", "sec_fee": False}})
    code = """
class A(QCAlgorithm):
    def initialize(self):
        self.set_start_date(2024, 1, 2)
        s = self.add_equity("AAA").symbol
        self.inds = {"trima": self.trima(s, 10), "t3": self.T3(s, 5), "tsi": self.tsi(s), "ultosc": self.ultosc(s),
                     "cmf": self.cmf(s, 20), "vtx": self.vtx(s, 14), "hi_mid": self.midpoint(s, 14, Field.HIGH),
                     "sr": self.sr(s, 20), "fi": self.fi(s, 13)}
        self.seen = {}
    def on_data(self, data):
        for k, i in self.inds.items():
            if i.is_ready:
                self.seen[k] = i.current.value
"""
    st = codelab.load_strategy(code)
    codelab.backtest(None, d, {"capital": 100_000}, "2024-01-02", on_bar=st["on_bar"])
    seen = st["on_bar"].state["algo"].seen
    for key, ind, bars in (("trima", Q.TriangularMovingAverage(10), False), ("t3", Q.T3MovingAverage(5), False),
                           ("tsi", Q.TrueStrengthIndex(), False), ("ultosc", Q.UltimateOscillator(), True),
                           ("cmf", Q.ChaikinMoneyFlow(20), True), ("vtx", Q.VortexIndicator(14), True),
                           ("sr", Q.SharpeRatio(20), False), ("fi", Q.ForceIndex(13), True)):
        ref = _feed(ind, ohlcv, bars)
        assert seen[key] == pytest.approx(ref.iloc[-1], rel=1e-9) or seen[key] == pytest.approx(ref.iloc[-2], rel=1e-9), key
    hi = (ohlcv.high.rolling(14).max() + ohlcv.high.rolling(14).min()) / 2
    assert seen["hi_mid"] in (pytest.approx(hi.iloc[-1]), pytest.approx(hi.iloc[-2]))      # the selector reads the high


def test_names_are_exported_for_strategy_code():
    for n in ("TriangularMovingAverage", "T3MovingAverage", "KnowSureThing", "UltimateOscillator", "ChaikinMoneyFlow",
              "VortexIndicator", "SortinoRatio", "StochasticRelativeStrengthIndex", "ForceIndex"):
        assert Q.NAMES[n] is getattr(Q, n)
    assert len(Q._MORE_INDICATORS) == 29
