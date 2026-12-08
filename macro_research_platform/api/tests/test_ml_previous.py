"""Change since last month: from the forecast log, same model, latest earlier month."""
import sqlite3

from api.ml import engine


def test_previous_forecast_and_change(monkeypatch, tmp_path):
    db = tmp_path / "f.sqlite"

    def conn():
        c = sqlite3.connect(db)
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(engine, "_conn", conn)
    monkeypatch.setattr(engine, "_init", lambda: None)
    with conn() as c:
        c.execute("CREATE TABLE ml_forecasts (task, model, month, probability, logged_at)")
        c.executemany("INSERT INTO ml_forecasts VALUES (?,?,?,?,?)", [
            ("t", "champion", "2026-10", 0.40, "2026-10-02"), ("t", "champion", "2026-11", 0.50, "2026-11-03"),
            ("t", "forest", "2026-11", 0.90, "2026-11-03"), ("t", "champion", "2026-12", 0.66, "2026-12-01")])
    p = engine.previous_forecast("t", "champion", "2026-12", 0.66)
    assert p == {"month": "2026-11", "probability": 0.5, "logged_at": "2026-11-03", "change_pp": 16.0}
    assert engine.previous_forecast("t", "champion", "2026-10", 0.4) is None        # nothing earlier
    assert engine.previous_forecast("t", "deep_sequence", "2026-12", 0.5) is None    # versioned key: not comparable
    assert engine.previous_forecast("t", "forest", "2026-12", 0.8)["change_pp"] == -10.0
