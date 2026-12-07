"""US net liquidity (dashboard_sections.net_liquidity): Fed assets − TGA − reverse repo on H.4.1 dates."""
from datetime import date, timedelta

from api.handlers.dashboard_sections import SectionInputs, net_liquidity
from api.handlers.macro_inputs import DatedSeries

WEDS = [(date(2025, 12, 3) + timedelta(weeks=i)).isoformat() for i in range(53)]


def _inputs(assets_step=-2000.0, rrp_missing_last=False, no_reserves=False):
    walcl = {d: 6_800_000 + assets_step * i for i, d in enumerate(WEDS)}          # $mn
    tga = {d: 900_000.0 for d in WEDS}                                             # $mn
    rrp = {d: 10.0 for d in (WEDS[:-1] if rrp_missing_last else WEDS)}            # $bn, daily (Wednesdays here)
    res = {d: 3_000_000 - 1000.0 * i for i, d in enumerate(WEDS)}
    fred = {"WALCL": DatedSeries.from_mapping("WALCL", walcl), "WTREGEN": DatedSeries.from_mapping("WTREGEN", tga),
            "RRPONTSYD": DatedSeries.from_mapping("RRPONTSYD", rrp)}
    if not no_reserves:
        fred["WRESBAL"] = DatedSeries.from_mapping("WRESBAL", res)
    return SectionInputs(fred=fred)


def test_net_liquidity_level_units_and_changes():
    out = net_liquidity(_inputs())
    # last week: assets 6,800,000 − 2000×52 = 6,696,000 $mn; − TGA 900,000 → 5,796 $bn; − RRP 10 → 5,786
    assert out["net"] == 5786.0 and out["unit"] == "$bn" and out["asOf"] == WEDS[-1]
    assert out["change4w"] == -8.0 and out["change13w"] == -26.0 and out["change52w"] == -104.0
    assert out["reserves"] == 2948.0 and out["reservesChange13w"] == -13.0
    assert out["trend"] == "Stable" and len(out["history"]) == 52


def test_trend_thresholds():
    assert net_liquidity(_inputs(assets_step=-10_000))["trend"] == "Contracting"     # −130bn over 13 weeks
    assert net_liquidity(_inputs(assets_step=+10_000))["trend"] == "Expanding"


def test_week_with_stale_component_is_left_out_not_invented():
    # RRP missing on the last Wednesday but present the week before (within the 7-day as-of window) → still used
    out = net_liquidity(_inputs(rrp_missing_last=True))
    assert out["asOf"] == WEDS[-1] and out["rrp"] == 10.0


def test_missing_reserves_is_null_and_missing_core_series_is_unavailable():
    out = net_liquidity(_inputs(no_reserves=True))
    assert out["reserves"] is None and out["reservesChange13w"] is None and out["net"] == 5786.0
    assert net_liquidity(SectionInputs()) is None
