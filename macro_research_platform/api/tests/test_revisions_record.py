"""The prospective record of estimate revisions (api/marketdata/revisions_record.py)."""
from datetime import date, timedelta

from api.marketdata import revisions_record as R


def test_collect_saves_one_row_per_symbol_per_day_and_skips_failures(tmp_path):
    db = tmp_path / "r.sqlite"
    seen = []

    def obs(s):
        seen.append(s)
        if s == "BAD":
            raise RuntimeError("no data")
        return {"direction": "rising", "eps": 2.0, "change_30d": .01, "change_90d": .02, "breadth_30d": .5, "close": 100.0}
    out = R.collect("2026-12-01", ["AAA", "BAD", "BBB"], path=db, observer=obs, pause=0)
    assert out["saved"] == 2 and out["failed"] == ["BAD"]
    again = R.collect("2026-12-01", ["AAA", "BAD", "BBB"], path=db, observer=obs, pause=0)
    assert again["saved"] == 0 and again["already"] == 2 and seen.count("AAA") == 1     # not fetched twice a day


def test_score_waits_for_matured_returns_then_compares_with_the_median(tmp_path):
    db = tmp_path / "r.sqlite"
    start = date(2026, 1, 5)
    names = [f"S{i}" for i in range(12)]
    with R.connect(db) as c:
        for k in range(40):                                            # 40 capture days, then the same names 91+ days on
            for d in (start + timedelta(days=k), start + timedelta(days=k + 91)):
                for i, s in enumerate(names):
                    direction = "rising" if i < 3 else "falling" if i >= 9 else "stable"
                    grow = 1.10 if i < 3 else 0.95 if i >= 9 else 1.0
                    close = 100.0 * (grow if d >= start + timedelta(days=91) else 1.0)
                    c.execute("INSERT OR IGNORE INTO observations VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (d.isoformat(), s, "x", direction, None, None, None, None, close, "{}"))
    early = R.score(today=start + timedelta(days=30), path=db)
    assert early["matured_days"] == 0 and early["status"].startswith("collecting")
    late = R.score(today=start + timedelta(days=200), path=db)
    assert late["status"] == "scored" and late["rising_minus_median"] > 0 > late["falling_minus_median"]
