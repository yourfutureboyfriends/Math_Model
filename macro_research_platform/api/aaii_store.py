"""
The AAII Investor Sentiment Survey, kept on the platform (shared by every fund — it's public market data).

Since Nov 2026 aaii.com refuses automated downloads (a bot check in place of the spreadsheet), and the full history is
a paid member benefit; there is no free API. AAII still publishes each week's bullish / neutral / bearish shares on its
public survey page, so a person can read them there and enter them here. This store keeps:

  download   every week the automated download returned, whenever it worked (so history is never lost again)
  manual     weeks typed in from aaii.com, with who entered them and when

Percentiles are computed over the weeks held, and say how many — never "since 1987" when the store doesn't reach back
that far.
"""
from __future__ import annotations

from api.core.app_db import connect as connect_db
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

TOLERANCE = 1.5          # bullish + neutral + bearish must add up to 100 within this (AAII rounds to 0.1)
_ready: set = set()


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    from api.core.app_db import app_db_path
    path = app_db_path()
    c = connect_db(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.execute("""CREATE TABLE IF NOT EXISTS aaii_weeks (
                date TEXT PRIMARY KEY, bullish REAL NOT NULL, neutral REAL NOT NULL, bearish REAL NOT NULL,
                source TEXT NOT NULL, entered_by TEXT, entered_at TEXT NOT NULL)""")
            _ready.add(path)
        with c:
            yield c
    finally:
        c.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def check(row: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    """A clean week: date (YYYY-MM-DD, not in the future) and the three shares in percent adding up to ~100."""
    today = today or date.today()
    try:
        d = date.fromisoformat(str(row.get("date"))[:10])
    except ValueError:
        raise ValueError(f"date must be YYYY-MM-DD (got {row.get('date')!r})")
    if d > today:
        raise ValueError(f"{d} is in the future")
    vals = []
    for k in ("bullish", "neutral", "bearish"):
        try:
            v = float(row.get(k))
        except (TypeError, ValueError):
            raise ValueError(f"{d}: {k} must be a number (percent)")
        if not 0 <= v <= 100:
            raise ValueError(f"{d}: {k} must be between 0 and 100 (percent, not a fraction)")
        vals.append(v)
    if abs(sum(vals) - 100) > TOLERANCE:
        raise ValueError(f"{d}: bullish + neutral + bearish add up to {sum(vals):.1f}%, not 100%")
    return {"date": d.isoformat(), "bullish": round(vals[0], 1), "neutral": round(vals[1], 1), "bearish": round(vals[2], 1)}


_ROW = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2,4})|(\d{4})-(\d{2})-(\d{2})")


def parse_paste(text: str) -> List[Dict[str, Any]]:
    """Rows pasted from AAII's results table: a date (M/D/YYYY or YYYY-MM-DD) then bullish, neutral, bearish in percent
    ("11/26/2026 38.2% 30.1% 31.7%"). Lines without a date are skipped (headers)."""
    out = []
    for line in (text or "").splitlines():
        m = _ROW.search(line)
        if not m:
            continue
        if m.group(1):
            y = int(m.group(3))
            y = y + 2000 if y < 100 else y
            d = date(y, int(m.group(1)), int(m.group(2)))
        else:
            d = date(int(m.group(4)), int(m.group(5)), int(m.group(6)))
        nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", line[m.end():])][:3]
        if len(nums) < 3:
            raise ValueError(f"{d}: expected bullish, neutral and bearish on the line")
        out.append({"date": d.isoformat(), "bullish": nums[0], "neutral": nums[1], "bearish": nums[2]})
    if not out:
        raise ValueError("no dated rows found — paste lines like '11/26/2026 38.2% 30.1% 31.7%'")
    return out


def save(rows: List[Dict[str, Any]], source: str, user: Optional[str] = None) -> int:
    """Store weeks. A downloaded week never overwrites one entered by hand for the same date unless it agrees."""
    clean = [check(r) for r in rows]
    n = 0
    with _conn() as c:
        for r in clean:
            if source == "download":
                cur = c.execute("SELECT source FROM aaii_weeks WHERE date = ?", (r["date"],)).fetchone()
                if cur and cur["source"] == "manual":
                    continue
            c.execute("""INSERT INTO aaii_weeks (date, bullish, neutral, bearish, source, entered_by, entered_at) VALUES (?,?,?,?,?,?,?)
                         ON CONFLICT(date) DO UPDATE SET bullish = excluded.bullish, neutral = excluded.neutral,
                         bearish = excluded.bearish, source = excluded.source, entered_by = excluded.entered_by,
                         entered_at = excluded.entered_at""",
                      (r["date"], r["bullish"], r["neutral"], r["bearish"], source, user, _now()))
            n += 1
    return n


def weeks() -> List[Dict[str, Any]]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM aaii_weeks ORDER BY date")]


def summary(rows: List[Dict[str, Any]], source: str) -> Dict[str, Any]:
    """The same answer the download gives (latest week, spread percentile, averages, contrarian reading) from stored
    weeks; the percentile says how many weeks it's over."""
    from api.marketdata.freedata import _pct_rank
    hist = [{"date": r["date"], "bullish": r["bullish"], "neutral": r["neutral"], "bearish": r["bearish"],
             "spread": round(r["bullish"] - r["bearish"], 1)} for r in sorted(rows, key=lambda x: x["date"])]
    last = hist[-1]
    spreads = [h["spread"] for h in hist]
    pct = _pct_rank(spreads, last["spread"]) if len(hist) >= 2 else None
    short = len(hist) < 52
    return {"latest": last, "spread_percentile": pct, "percentile_weeks": len(hist), "percentile_short": short,
            "average_bullish": round(sum(h["bullish"] for h in hist) / len(hist), 1),
            "average_bearish": round(sum(h["bearish"] for h in hist) / len(hist), 1),
            "contrarian": ("not enough history" if short else
                           "bullish (crowd very bearish)" if pct is not None and pct <= 10
                           else "bearish (crowd very bullish)" if pct is not None and pct >= 90 else "neutral"),
            "history": hist, "since": hist[0]["date"], "source": source,
            "manual_weeks": sum(1 for r in rows if r.get("source") == "manual")}
