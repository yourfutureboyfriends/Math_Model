"""Caches must not trust a stamp from the future or save an empty build as a success (audit, 2 Dec 2026)."""
import json
import time

import pytest

from api import research_indicators as ri
from api.core.freshness import stamp_age
from api.handlers import macro_inputs as MI


def test_stamp_age():
    now = 1_000_000.0
    assert stamp_age(now - 60, now) == 60
    assert stamp_age(now + 60, now) == 0                 # small clock skew is tolerated
    assert stamp_age(now + 86400 * 120, now) == float("inf")
    assert stamp_age(None, now) == float("inf") and stamp_age("x", now) == float("inf")


@pytest.mark.parametrize("v,expected", [(None, True), ({}, True), ([], True), ({"a": {}, "b": []}, True),
                                        ({"a": {"2020-01": 1.0}, "b": {}}, False), ([1], False), ({"n": 0}, False)])
def test_hollow(v, expected):
    assert ri.hollow(v) is expected


@pytest.fixture
def disk(tmp_path, monkeypatch):
    monkeypatch.setattr(MI, "_DISK_DIR", tmp_path)
    return tmp_path


def test_an_empty_build_is_not_saved_and_the_good_copy_is_served(disk):
    (disk / "ri_x.json").write_text(json.dumps({"saved_at": time.time() - 3 * 86400, "data": {"s": {"2020-01": 1.0}}}))
    data, status = ri._cached("x", lambda: {"s": {}})
    assert status == "stale-cache" and data == {"s": {"2020-01": 1.0}}
    assert json.loads((disk / "ri_x.json").read_text())["data"] == {"s": {"2020-01": 1.0}}


def test_an_empty_build_with_no_copy_is_returned_unsaved(disk):
    data, status = ri._cached("y", lambda: {})
    assert (data, status) == ({}, "empty") and not (disk / "ri_y.json").exists()


def test_a_saved_empty_copy_is_rebuilt_even_if_fresh(disk):
    (disk / "ri_z.json").write_text(json.dumps({"saved_at": time.time(), "data": {"s": {}}}))
    data, status = ri._cached("z", lambda: {"s": {"2020-01": 2.0}})
    assert status == "ok" and data == {"s": {"2020-01": 2.0}}


def test_universe_cache_dated_in_the_future_is_refetched(tmp_path, monkeypatch):
    import requests
    from api import stock_ideas
    f = tmp_path / "u.json"
    f.write_text(json.dumps({"saved_at": time.time() + 86400 * 100, "symbols": {"AAA": "Tech"}}))
    monkeypatch.setattr(stock_ideas, "UNIVERSE_FILE", f)
    calls = []

    def get(*a, **k):
        calls.append(a[0])
        raise requests.ConnectionError("offline")
    monkeypatch.setattr(requests, "get", get)
    stock_ideas.load_universe()
    assert calls and "wikipedia" in calls[0]          # not served as fresh: a refresh was attempted


def test_universe_cache_that_is_current_is_served(tmp_path, monkeypatch):
    import requests
    from api import stock_ideas
    f = tmp_path / "u.json"
    f.write_text(json.dumps({"saved_at": time.time() - 60, "symbols": {"AAA": "Tech"}}))
    monkeypatch.setattr(stock_ideas, "UNIVERSE_FILE", f)
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("fetched although the copy is current"))
    assert stock_ideas.load_universe() == {"AAA": "Tech"}


def test_daily_backup_includes_platform_records(tmp_path, monkeypatch):
    import sqlite3
    from api import backup as B
    rec = tmp_path / "processed"
    (rec / "fedwatch").mkdir(parents=True)
    (rec / "fedwatch" / "2026-12-01.json").write_text("{}")
    with sqlite3.connect(rec / "revisions_record.sqlite") as c:
        c.execute("CREATE TABLE observations (day TEXT)")
        c.execute("INSERT INTO observations VALUES ('2026-12-01')")
    monkeypatch.setattr(B, "RECORDS_ROOT", rec)
    monkeypatch.setattr(B, "_sources", lambda: [])
    run = B.run_backup(tmp_path / "out")
    names = {r["file"] for r in run["records"]}
    assert {"records/revisions_record.sqlite", "records/fedwatch"} <= names
    db = next(r for r in run["records"] if r["file"].endswith(".sqlite"))
    assert db["integrity_ok"] is True
    day = next(p for p in (tmp_path / "out").iterdir() if p.is_dir())
    assert (day / "records" / "fedwatch" / "2026-12-01.json").exists()


def test_yahoo_history_survives_the_removal_of_raise_errors():
    import pandas as pd
    import pytest
    from api.marketdata.core import _history

    class Old:                                   # still accepts raise_errors
        def history(self, raise_errors=False, **kw):
            return pd.DataFrame({"Close": [1.0]})

    class New:                                   # argument removed; failure = empty frame
        def __init__(self, empty): self.empty = empty
        def history(self, **kw):
            if "raise_errors" in kw:
                raise TypeError("history() got an unexpected keyword argument 'raise_errors'")
            return pd.DataFrame() if self.empty else pd.DataFrame({"Close": [2.0]})
    assert _history(Old(), {"period": "1mo"})["Close"].iloc[0] == 1.0
    assert _history(New(False), {"period": "1mo"})["Close"].iloc[0] == 2.0
    with pytest.raises(ValueError):
        _history(New(True), {"period": "1mo"})


def test_short_ttl_cache_can_serve_stale_while_refreshing(monkeypatch):
    import time
    from api.marketdata import core
    refreshed = []
    monkeypatch.setattr(core, "_refresh_later", lambda key, fn: refreshed.append(key))
    monkeypatch.setattr(core, "_disk_load", lambda key: None)
    monkeypatch.setattr(core, "_disk_save", lambda key, val: None)
    core._cache["t:swr"] = (time.time() - 300, {"v": 1})            # 5 minutes old, TTL 2 minutes
    out = core._cached("t:swr", 120, lambda: {"v": 2}, swr_window=900)
    assert out["v"] == 1 and out["stale"] and refreshed == ["t:swr"]   # served at once, refreshed behind
    core._cache["t:block"] = (time.time() - 300, {"v": 1})
    assert core._cached("t:block", 120, lambda: {"v": 2})["v"] == 2      # default: a short TTL still rebuilds
    core._cache.pop("t:swr", None); core._cache.pop("t:block", None)
