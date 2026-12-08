"""The modules no test reached: the macro calendar (FOMC page parsing, the Fed's blackout rule, its TTL cache), the
single regime classification, exit-rule evidence (how signals turn into trades) and the Strategy Lab's plain-language
findings."""
from __future__ import annotations

from datetime import date

import numpy as np
import pytest

FOMC_HTML = """
<div class="panel"><div class="panel-heading"><h4>2026 FOMC Meetings</h4></div>
  <div class="fomc-meeting"><div class="fomc-meeting__month">January</div><div class="fomc-meeting__date">27-28</div></div>
  <div class="fomc-meeting"><div class="fomc-meeting__month">Apr/May</div><div class="fomc-meeting__date">30-1</div></div>
  <div class="fomc-meeting"><div class="fomc-meeting__month">June</div><div class="fomc-meeting__date">16-17*</div></div>
  <div class="fomc-meeting"><div class="fomc-meeting__month">July</div><div class="fomc-meeting__date">9 (notation vote)</div></div>
</div>
<div class="panel"><div class="panel-heading"><h4>Other things</h4></div>
  <div class="fomc-meeting"><div class="fomc-meeting__month">March</div><div class="fomc-meeting__date">1-2</div></div>
</div>"""


def test_fomc_page_parsing():
    from api.macro_calendar import _parse_fomc_calendar
    assert _parse_fomc_calendar(FOMC_HTML) == [("2026-01-27", "2026-01-28"), ("2026-04-30", "2026-05-01"),
                                               ("2026-06-16", "2026-06-17")]      # spans a month; notation vote skipped
    assert _parse_fomc_calendar("<html></html>") == []


def test_fed_blackout_starts_the_second_saturday_before():
    from api.macro_calendar import _fomc_blackout_start
    assert _fomc_blackout_start(date(2026, 12, 8)) == date(2026, 11, 28)          # Tue 8 Dec → Sat 28 Nov
    assert _fomc_blackout_start(date(2026, 1, 27)) == date(2026, 1, 17)
    first = date(2026, 6, 13)                                                     # a Saturday itself: a week before that
    assert _fomc_blackout_start(first) == date(2026, 5, 30)


def test_ttl_cache_keeps_answers_but_not_failures():
    from api.macro_calendar import lru_cache_with_ttl
    calls = []

    @lru_cache_with_ttl(60)
    def f(x):
        calls.append(x)
        return [] if x == "fail" else [x]
    assert f("a") == ["a"] and f("a") == ["a"] and calls == ["a"]
    f("fail"); f("fail")
    assert calls == ["a", "fail", "fail"]                                         # an empty answer is retried


@pytest.mark.parametrize("growth, inflation, regime", [(3.5, 2.0, "Goldilocks"), (3.5, 4.0, "Reflation"),
                                                       (1.0, 4.0, "Stagflation"), (1.0, 2.0, "Slowdown")])
def test_regime_classification(growth, inflation, regime):
    from api.regime_context import build_regime_context
    rc = build_regime_context(growth, inflation, liquidity_zscore=0.123, duration_fn=lambda: 5)
    assert rc.regime == regime and rc.duration_months == 5 and rc.liquidity_zscore == 0.12
    assert rc.growth_zscore == round((growth - 2.2) / 2.0, 2) and rc.inflation_zscore == round((inflation - 2.5) / 1.5, 2)
    assert abs(sum(s["prob"] for s in rc.scenario_labels) - 1) < 1e-9
    with pytest.raises(Exception):
        rc.regime = "Goldilocks"                                                  # frozen: no section can change it


def test_regime_thresholds():
    from api.regime_context import build_regime_context
    # above target means inflation z > 0.3 (about 2.95%); growth at trend is not above it
    assert build_regime_context(2.2, 2.9).regime == "Slowdown"
    assert build_regime_context(2.2, 3.0).regime == "Stagflation"
    assert build_regime_context(2.21, 3.0).regime == "Reflation"


def test_exit_evidence_hold_baseline_takes_signals_one_at_a_time():
    from api.exit_evidence import _trades
    n = 400
    c = np.linspace(100, 140, n)
    sig = np.zeros(n)
    sig[[250, 270, 300, 330, 350]] = 1                # one before the 260-day warm-up; 300 and 330 fall inside a trade
    t = _trades(c, c, c, sig, "hold63")
    assert len(t) == 2                                # 270 → 333, then 350 → 399 (the last day), one at a time
    assert t[0]["days"] == 63 and t[0]["ret"] == pytest.approx(c[333] / c[270] - 1)
    assert t[1]["days"] == n - 1 - 350
    assert all(x["r"] == 0.0 for x in t)


def test_strategy_lab_findings():
    from api import strategy_lab as sl
    keys = sl.PRIMARY
    sp = {k: {"sharpe": 0.5 + 0.1 * i, "max_drawdown": -0.2} for i, k in enumerate(keys)}
    sp["combined"] = {"sharpe": 1.2, "max_drawdown": -0.1}
    sp["trend"]["years"] = {"2008": 0.18}
    corr = {a: {b: (1.0 if a == b else 0.5) for b in keys} for a in keys}
    corr[keys[0]][keys[2]] = corr[keys[2]][keys[0]] = -0.1
    strategies = [{"key": keys[1], "label": sl.LABELS[keys[1]], "deflated_sharpe": 0.3}]
    out = sl.findings({"same_period": sp, "correlation": corr, "strategies": strategies, "trials": 12})
    titles = [f["title"] for f in out]
    assert titles[0] == "Diversification" and out[0]["tone"] == "good"
    assert out[1]["title"] == "Least correlated pair" and "-0.10" in out[1]["text"]
    assert "Trend in 2008" in titles and any("not significant" in t for t in titles)
