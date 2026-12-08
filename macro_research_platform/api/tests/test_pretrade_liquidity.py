"""Pre-trade liquidity (api/liquidity.py, 2026-11-29): the order as a share of average daily volume and the days to
exit the traded name are checked before an order — unknown volume blocks, FX and indices are exempt."""
import pytest

from api import liquidity
from api.calculations.limits import merge_limits, pretrade_check
from api.routers import fund as fr


def test_order_metrics():
    m = liquidity.order_metrics("ISF.L", held=10_000, quantity=50_000, adv=100_000)
    assert m["before"] == {"order_pct_adv": 0.0, "liquidity_days": 0.5}                 # 10k / (20% × 100k)
    assert m["after"]["order_pct_adv"] == pytest.approx(0.5) and m["after"]["liquidity_days"] == 3.0
    assert m["detail"]["avg_daily_volume"] == 100_000 and m["detail"]["after"] == 60_000
    unknown = liquidity.order_metrics("XYZ", 0, 10, None)
    assert unknown["after"] == {"order_pct_adv": None, "liquidity_days": None} and unknown["detail"]["source"] == "no volume data"
    sell = liquidity.order_metrics("ISF.L", held=60_000, quantity=-50_000, adv=100_000)
    assert sell["after"]["liquidity_days"] == 0.5 < sell["before"]["liquidity_days"]     # selling reduces it


def test_fx_and_indices_have_no_volume_limit():
    assert liquidity.no_exchange_volume("GBPUSD=X") and liquidity.no_exchange_volume("^GSPC")
    assert not liquidity.no_exchange_volume("CSPX.L") and not liquidity.no_exchange_volume("AAPL")


def test_volume_limits_warn_and_block():
    lim = {"liquidity_days": merge_limits({})["liquidity_days"], "order_pct_adv": fr._order_pct_adv_limit({})}
    big = liquidity.order_metrics("ISF.L", 0, 30_000, 100_000)                           # 30% of ADV, 1.5 days
    r = pretrade_check(big["before"], big["after"], lim)
    assert r["decision"] == "BLOCK" and any("30.0% of daily volume" in x for x in r["reasons"])
    mid = liquidity.order_metrics("ISF.L", 0, 15_000, 100_000)
    assert pretrade_check(mid["before"], mid["after"], lim)["decision"] == "WARN"          # over the 10% soft limit
    slow = liquidity.order_metrics("ISF.L", 100_000, 5_000, 100_000)                     # 5.25 days to exit
    r = pretrade_check(slow["before"], slow["after"], lim)
    assert r["decision"] == "BLOCK" and any("Days to liquidate" in x for x in r["reasons"])
    small = liquidity.order_metrics("ISF.L", 0, 5_000, 100_000)
    assert pretrade_check(small["before"], small["after"], lim)["decision"] == "PASS"


def test_the_order_size_limit_takes_the_funds_override():
    assert fr._order_pct_adv_limit({"order_pct_adv": {"soft": 0.05, "hard": 0.15}})[("soft")] == 0.05
    assert fr._order_pct_adv_limit({"order_pct_adv": {"soft": 0.5, "hard": 0.15}})["soft"] == 0.15      # soft ≤ hard
    assert fr._order_pct_adv_limit(None) == liquidity.ORDER_PCT_ADV
