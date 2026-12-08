"""Connected research: private-company cases, exact evidence-version links, before/after comparison, change review,
research packages; SEC original-vs-amended provenance; ALFRED revision comparison (provider stubbed)."""
import pytest
from pydantic import ValidationError

from api.tests.test_connected_workflows import database  # noqa: F401  (isolated store fixture)
from api.routers.research_workbench import Case
from api.workflows import evidence, store, workbench


def body(**kw):
    base = dict(title="Case", thesis="Demand improves", invalidation="Margins deteriorate")
    base.update(kw)
    return Case(**base).model_dump(mode="json")


def test_a_private_company_case_needs_no_ticker_and_exactly_one_subject(database):
    c = workbench.save_case("f", "u", "case:priv", body(company={"jurisdiction": "GB", "registry": "companies_house", "number": "9999901"}))
    assert c["payload"]["symbol"] is None and c["payload"]["company"]["key"] == "GB:companies_house:09999901"
    assert workbench.subject_of(c["payload"]) == {"type": "private_company", "key": "GB:companies_house:09999901",
                                                  "label": "GB companies_house 09999901"}
    with pytest.raises(ValueError, match="exactly one subject"):
        workbench.save_case("f", "u", "case:none", body())
    with pytest.raises(ValueError, match="exactly one subject"):
        workbench.save_case("f", "u", "case:both", body(symbol="TEST", company={"jurisdiction": "GB", "registry": "companies_house", "number": "09999901"}))
    with pytest.raises(ValueError, match="source link"):
        workbench.save_case("f", "u", "case:m", body(company={"jurisdiction": "DE", "registry": "manual", "number": "HRB1"}))
    with pytest.raises(ValidationError):
        Case(title="x", thesis="x", invalidation="x", company={"jurisdiction": "GB", "registry": "scraped_site", "number": "1"})


def test_exact_version_links_and_field_level_comparison(database):
    store.put("f", "u", "obs", "observation", {"kind": "earnings", "symbol": "TEST", "payload": {"eps": 1, "source": "Issuer"}})
    store.put("f", "u", "obs", "observation", {"kind": "earnings", "symbol": "TEST", "payload": {"eps": 2, "source": "Issuer"}}, 1)
    v1 = workbench.evidence_version("f", "u", "obs", 1)
    assert v1["link"] == "/api/v1/workflows/workbench/records/obs/versions/1" and v1["sha256"] == evidence.digest(v1["payload"])
    assert v1["payload"]["payload"]["eps"] == 1                                    # the exact old version, not today's
    cmp = workbench.compare_versions("f", "u", "obs", 1, 2)
    assert cmp["changes"] == [{"field": "payload.eps", "before": 1, "after": 2, "change": "changed"}]
    with pytest.raises(ValueError):
        workbench.evidence_version("other", "u", "obs", 1)                         # tenant isolation


def test_changes_since_last_review_show_newer_evidence_and_events_without_a_verdict(database, monkeypatch):
    monkeypatch.setattr(store, "now", lambda: "2026-01-01T00:00:00+00:00")
    store.put("f", "u", "obs", "observation", {"kind": "earnings", "symbol": "TEST", "payload": {"eps": 1}})
    workbench.save_case("f", "u", "case:a", body(symbol="TEST", evidence=[{"id": "obs", "version": 1}],
                                                 status="reviewed", decision="Hold", review_reason="Q4 results"))
    monkeypatch.setattr(store, "now", lambda: "2026-01-05T00:00:00+00:00")
    store.put("f", "u", "obs", "observation", {"kind": "earnings", "symbol": "TEST", "payload": {"eps": 3}}, 1,
              event={"symbol": "TEST", "summary": "EPS revised"})
    store.put("f", "u", "news", "observation", {"kind": "document", "symbol": "TEST", "payload": {"text": "x"}})
    ch = workbench.case_changes("f", "u", "case:a")
    assert ch["since"] == "2026-01-01T00:00:00+00:00" and ch["since_basis"] == "last recorded review"
    e = ch["evidence"][0]
    assert e["status"] == "newer_version" and e["pinned_version"] == 1 and e["current_version"] == 2
    assert e["changes"][0]["field"] == "payload.eps" and e["pinned_link"].endswith("/versions/1")
    assert [c["id"] for c in ch["new_captures"]] == ["news"] and ch["events"][0]["summary"] == "EPS revised"
    assert ch["review_reason"] == "Q4 results" and "does not show the thesis is wrong" in ch["note"]


def test_research_package_contains_pinned_versions_decisions_and_a_checksum(database):
    store.put("f", "u", "obs", "observation", {"kind": "earnings", "symbol": "TEST",
                                               "payload": {"eps": 1, "source_url": "https://example.com/q4"}})
    workbench.save_case("f", "u", "case:p", body(symbol="TEST", assumptions="Margins stable", evidence=[{"id": "obs", "version": 1}]))
    workbench.save_case("f", "u", "case:p", body(symbol="TEST", assumptions="Margins stable", evidence=[{"id": "obs", "version": 1}],
                                                 status="reviewed", decision="Initiate", expected_version=1))
    store.put("f", "u", "obs", "observation", {"kind": "earnings", "symbol": "TEST", "payload": {"eps": 9}}, 1)
    pkg = workbench.case_package("f", "u", "case:p")
    ev = pkg["evidence"][0]
    assert ev["version"] == 1 and ev["record"]["payload"]["eps"] == 1 and ev["matches_pin"] is True
    assert ev["source_url"] == "https://example.com/q4"
    assert [d["decision"] for d in pkg["decisions"]] == ["Initiate", ""] and pkg["case"]["assumptions"] == "Margins stable"
    content = {k: v for k, v in pkg.items() if k != "sha256"}
    assert pkg["sha256"] == evidence.digest(content)


# ── SEC: original filing kept; later amendments / restatements kept separately ──────────────────────────────────
def test_annual_keeps_the_original_and_records_a_later_restatement():
    from api.providers import sec_edgar as s
    pts = [{"start": "2024-01-01", "end": "2024-12-31", "val": 100, "filed": "2025-02-20", "accn": "A1", "form": "10-K", "fy": 2024},
           {"start": "2024-01-01", "end": "2024-12-31", "val": 96, "filed": "2025-05-01", "accn": "A2", "form": "10-K/A", "fy": 2024},
           {"start": "2023-01-01", "end": "2023-12-31", "val": 80, "filed": "2024-02-20", "accn": "B1", "form": "10-K", "fy": 2023},
           {"start": "2023-01-01", "end": "2023-12-31", "val": 80, "filed": "2025-02-20", "accn": "A1", "form": "10-K", "fy": 2024}]
    rows = {r["end"]: r for r in s.annual_with_history(pts)}
    r24, r23 = rows["2024-12-31"], rows["2023-12-31"]
    assert r24["val"] == 100 and r24["accn"] == "A1" and r24["status"] == "restated" and r24["amended_later"] is True
    assert r24["later_versions"] == [{"val": 96.0, "filed": "2025-05-01", "accn": "A2", "form": "10-K/A", "amendment": True, "differs": True}]
    assert r23["val"] == 80 and r23["status"] == "re_reported_unchanged" and r23["amended_later"] is False
    assert [r["val"] for r in s.annual(pts)] == [80.0, 100.0]                    # existing point-in-time output unchanged


def test_trailing_twelve_months_lists_its_quarters():
    from api.providers import sec_edgar as s
    q = [{"end": e, "start": st, "val": v, "filed": f, "accn": a, "form": fm, "derived": d} for e, st, v, f, a, fm, d in [
        ("2025-03-31", "2025-01-01", 10.0, "2025-05-01", "Q1", "10-Q", False), ("2025-06-30", "2025-04-01", 11.0, "2025-08-01", "Q2", "10-Q", False),
        ("2025-09-30", "2025-07-01", 12.0, "2025-11-01", "Q3", "10-Q", False), ("2025-12-31", "2025-10-01", 13.0, "2026-02-20", "K", "10-K", True)]]
    t = s.ttm(q)[0]
    assert t["val"] == 46.0 and t["filed"] == "2026-02-20" and t["derived"] is True
    assert [c["accn"] for c in t["components"]] == ["Q1", "Q2", "Q3", "K"] and t["components"][3]["derived"] is True


# ── ALFRED revision comparison and the release ledger ───────────────────────────────────────────────────────────
VINTAGES = [{"date": "2026-08-01", "value": 150.0, "available_from": "2026-09-05", "available_until": "2026-10-02"},
            {"date": "2026-08-01", "value": 142.0, "available_from": "2026-10-03", "available_until": "9999-12-31"},
            {"date": "2026-09-01", "value": 120.0, "available_from": "2026-10-03", "available_until": "9999-12-31"}]


def test_revision_comparison_uses_vintage_dates_and_is_marked_imported(monkeypatch):
    from api.providers import alfred
    monkeypatch.setattr(alfred, "vintage_history", lambda series, start="": list(VINTAGES))
    r = alfred.revision_comparison("PAYEMS", "2026-08-01")
    aug = r["observations"][0]
    assert aug == {"period": "2026-08-01", "first_value": 150.0, "first_vintage_date": "2026-09-05", "latest_value": 142.0,
                   "latest_vintage_date": "2026-10-03", "vintages": 2, "revision": -8.0}
    assert "T" not in aug["first_vintage_date"]                                   # a date, never an invented time
    assert r["imported_history"] is True and r["counts_as_prospective_evidence"] is False
    assert r["inputs_sha256"] == alfred.revision_comparison("PAYEMS", "2026-08-01")["inputs_sha256"]
    with pytest.raises(ValueError):
        alfred.revision_comparison("MADEUP")


def test_ledger_actual_and_official_first_release_stay_distinct(database, monkeypatch):
    from api.providers import alfred
    from api.workflows import macro_releases
    monkeypatch.setattr(alfred, "vintage_history", lambda series, start="": list(VINTAGES))
    a = macro_releases.add("f", "u", {"entry_type": "actual", "country": "US", "indicator": "Nonfarm payrolls",
                                      "reference_period": "2026-08", "units": "thousands", "transformation": "level change",
                                      "seasonal_adjustment": "SA", "value": 151.0, "source": "Captured release page",
                                      "source_url": "https://www.bls.gov/news.release/empsit.nr0.htm",
                                      "scheduled_at": "2026-09-05T12:30:00+00:00", "published_at": "2026-09-05T12:30:00+00:00",
                                      "forecast_basis": None, "linked_symbols": []})
    out = macro_releases.official_comparison("f", "u", a["event_id"], "PAYEMS")
    assert out["first_recorded_actual"]["value"] == 151.0 and out["official_first_release"] == {"value": 150.0, "vintage_date": "2026-09-05"}
    assert out["official_latest"]["value"] == 142.0 and out["counts_as_prospective_evidence"] is False
