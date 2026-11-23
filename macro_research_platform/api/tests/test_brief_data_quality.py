"""The daily brief says when its inputs are degraded (api/brief_delivery.py); receipts report a status."""
from api import brief_delivery as bd


def test_render_flags_degraded_inputs():
    text = bd.render({"date": "2026-11-23", "headline": "Reflation",
                      "dataQuality": {"status": "degraded", "reasons": ["US CPI, year on year: degraded — fallback source"]}})
    first, *rest = text.splitlines()
    assert first.endswith("[DATA DEGRADED]") and any("fallback source" in l for l in rest)


def test_render_clean_when_ok():
    text = bd.render({"date": "2026-11-23", "headline": "Reflation", "dataQuality": {"status": "ok", "reasons": []}})
    assert "DEGRADED" not in text


def test_data_quality_collects_contract_and_monitor_reasons(monkeypatch):
    from api import data_layer, source_monitor
    monkeypatch.setattr(data_layer, "get", lambda sid: {"label": sid, "status": "ok" if sid != "cpi_yoy" else "unavailable",
                                                        "reasons": ["all sources failed"]})
    monkeypatch.setattr(source_monitor, "status", lambda: {"sources": [{"name": "Fed EBP", "status": "stale"},
                                                                         {"name": "x", "status": "ok"}]})
    dq = bd.data_quality()
    assert dq["status"] == "degraded" and len(dq["reasons"]) == 2 and "Fed EBP: stale" in dq["reasons"][1]
