"""Disk-space early warning (api/storage.py)."""
import logging
from collections import namedtuple

from api import storage as S

DU = namedtuple("DU", "total used free")


def _setup(monkeypatch, tmp_path, free_gb):
    a = tmp_path / "processed"
    (a / "big").mkdir(parents=True, exist_ok=True)
    (a / "big" / "x.bin").write_bytes(b"0" * 3_000_000)
    (a / "small.json").write_text("{}")
    monkeypatch.setattr(S, "WATCHED", (a,))
    monkeypatch.setattr(S, "ROOT", tmp_path)
    monkeypatch.setattr(S, "_sizes", {"at": 0.0, "rows": None})
    monkeypatch.setattr(S, "SEC_FACTS", tmp_path / "no_sec")
    monkeypatch.setattr(S.shutil, "disk_usage", lambda p: DU(100 * 2**30, (100 - free_gb) * 2**30, free_gb * 2**30))


def test_levels_and_largest_stores(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, 50)
    s = S.status()
    assert s["level"] == "ok" and s["free_gb"] == 50 and s["used_pct"] == 50
    assert s["stores"][0]["path"] == "processed/big" and s["stores"][0]["bytes"] == 3_000_000
    for free, level in ((8, "low"), (1, "critical")):
        _setup(monkeypatch, tmp_path, free)
        assert S.status()["level"] == level


def test_daily_check_warns_when_low(monkeypatch, tmp_path, caplog):
    _setup(monkeypatch, tmp_path, 5)
    with caplog.at_level(logging.INFO, logger="api.storage"):
        S.check()
    assert any(r.levelno == logging.WARNING and "low" in r.getMessage() for r in caplog.records)
    _setup(monkeypatch, tmp_path, 50)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="api.storage"):
        S.check()
    assert not any(r.levelno >= logging.WARNING for r in caplog.records)


def test_sec_facts_unused_for_months_are_removed(tmp_path):
    import os
    import time
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    old.write_text("{}"); new.write_text("{}")
    t = time.time() - 200 * 86400
    os.utime(old, (t, t))
    out = S.prune_sec_facts(tmp_path, 180)
    assert out["removed"] == 1 and not old.exists() and new.exists()
