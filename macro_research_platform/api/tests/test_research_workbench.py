import copy
from datetime import datetime, timezone
import pytest
from pydantic import ValidationError
from api.tests.test_connected_workflows import database
from api.workflows import store, evidence, workbench, archive_jobs
from api.routers.research_workbench import Case, Document, Execution


def case_body(**kw):
    return Case(title="Company case", symbol="TEST", thesis="Demand improves", invalidation="Margins deteriorate", **kw).model_dump(mode="json")


def document(text, **kw):
    return Document(symbol="TEST", title="Report", source="Issuer", source_url="https://example.com/report",
                    document_type="annual", text=text, period_end="2025-12-31", **kw).model_dump(mode="json")


def fill(**kw):
    row = dict(symbol="TEST", side="BUY", quantity=10, expected_price=100, arrival_price=101, fill_price=102,
               fees=2, financing=0, borrow_cost=0, currency="USD", decision_at="2026-01-01T12:00:00Z",
               fill_at="2026-01-01T12:01:00Z", source_url="https://example.com/fill")
    row.update(kw)
    return row


def test_cases_pin_exact_versions_and_preserve_history(database):
    original = store.put("f", "u", "source", "observation", {"kind": "earnings", "payload": {"eps": 1}})
    saved = workbench.save_case("f", "u", "case:one", case_body(evidence=[{"id": "source", "version": 1}]))
    store.put("f", "u", "source", "observation", {"kind": "earnings", "payload": {"eps": 2}}, 1)
    assert saved["payload"]["evidence"][0]["sha256"] == evidence.digest(original["payload"])
    assert workbench.cases("other", "u") == workbench.cases("f", "other") == []
    with pytest.raises(store.Conflict):
        workbench.save_case("f", "u", "case:one", case_body())
    workbench.save_case("f", "u", "case:one", case_body(expected_version=1, decision="Keep reviewing", status="reviewed"))
    assert len(store.history("f", "u", "case:one")) == 2
    assert store.history("f", "u", "case:one")[1]["payload"]["decision"] == ""


def test_case_refs_cannot_cross_tenants_and_review_requires_reason(database):
    store.put("private", "u", "secret", "observation", {"payload": {}})
    with pytest.raises(ValueError, match="not found"):
        workbench.save_case("f", "u", "case:x", case_body(evidence=[{"id": "secret", "version": 1}]))
    with pytest.raises(ValueError, match="written decision"):
        workbench.save_case("f", "u", "case:x", case_body(status="reviewed"))


def test_briefing_exposure_is_unknown_not_zero_and_due_cases_are_linked(database):
    store.put("f", "u", "obs", "observation", {"payload": {}}, event={"symbol": "TEST", "summary": "New filing"})
    workbench.save_case("f", "u", "case:due", case_body(review_date="2020-01-01"))
    state = workbench.briefing("f", "u")
    assert len(state["due_cases"]) == 1
    assert state["events"][0]["known_direct_invested_weight"] is None
    assert state["events"][0]["case_ids"] == ["case:due"]
    assert state["events"][0]["priority_score"] == 130
    assert workbench.briefing("f", "other")["events"] == []


def test_documents_have_exact_passages_citations_and_checksums(database):
    a = workbench.capture_document("f", "u", document("Revenue grew.\nMargin fell."))
    b = workbench.capture_document("f", "u", document("Revenue grew.\nMargin improved."))
    result = workbench.compare_documents("f", "u", a["id"], b["id"], "margin")
    change = result["changes"][0]
    block = change["before"][0]
    assert document("Revenue grew.\nMargin fell.")["text"][block["start"]:block["end"]] == block["text"]
    assert result["right"]["source_url"] == "https://example.com/report"
    assert workbench.compare_documents("f", "u", a["id"], b["id"], "not present")["changes"] == []
    with pytest.raises(ValueError, match="not found"):
        workbench.compare_documents("f", "other", a["id"], b["id"])


def test_document_comparison_refuses_mixed_instruments_and_bad_sources(database):
    a = workbench.capture_document("f", "u", document("Before"))
    body = document("After"); body["symbol"] = "OTHER"
    b = workbench.capture_document("f", "u", body)
    with pytest.raises(ValueError, match="same instrument"):
        workbench.compare_documents("f", "u", a["id"], b["id"])
    with pytest.raises(ValueError):
        workbench.capture_document("f", "u", {**body, "source_url": "javascript:alert(1)"})
    with pytest.raises(ValueError, match="future"):
        workbench.capture_document("f", "u", {**body, "published_at": "2999-01-01T00:00:00Z"})


def test_historical_view_uses_receipt_and_case_version_not_claimed_publication(database, monkeypatch):
    monkeypatch.setattr(store, "now", lambda: "2026-01-02T00:00:00+00:00")
    workbench.capture_document("f", "u", document("Original", published_at="2020-01-01T00:00:00Z"))
    workbench.save_case("f", "u", "case:one", case_body())
    monkeypatch.setattr(store, "now", lambda: "2026-01-04T00:00:00+00:00")
    workbench.save_case("f", "u", "case:one", case_body(expected_version=1, outcome="Later knowledge"))
    assert workbench.historical_snapshot("f", "u", "2026-01-01T23:59:59Z")["observations"] == []
    result = workbench.historical_snapshot("f", "u", "2026-01-03T00:00:00Z")
    assert result["research"][0]["payload"]["outcome"] == ""
    assert result["coverage"]["integrity_verified"] == 1
    with pytest.raises(ValueError, match="future"):
        workbench.historical_snapshot("f", "u", "2999-01-01T00:00:00Z")


def test_symbol_filter_never_revives_superseded_case_versions(database, monkeypatch):
    monkeypatch.setattr(store, "now", lambda: "2026-01-01T00:00:00+00:00")
    workbench.save_case("f", "u", "case:one", case_body())
    monkeypatch.setattr(store, "now", lambda: "2026-01-02T00:00:00+00:00")
    body = case_body(expected_version=1); body["symbol"] = "OTHER"
    workbench.save_case("f", "u", "case:one", body)
    monkeypatch.setattr(store, "now", lambda: "2026-01-04T00:00:00+00:00")
    assert workbench.historical_snapshot("f", "u", "2026-01-03T00:00:00Z", "TEST")["research"] == []


def test_execution_cost_bridge_reconciles_buys_sells_and_missing_inputs():
    body = Execution(record_type="paper", base_currency="USD", fills=[fill()]).model_dump()
    result = workbench.execution_review(body)
    assert result["total_cost_base"] == pytest.approx(22)
    assert result["fills"][0]["latency_seconds"] == 60
    body["fills"] = [fill(side="SELL", expected_price=102, arrival_price=101, fill_price=100)]
    assert workbench.execution_review(body)["total_cost_base"] == pytest.approx(22)
    body["fills"] = [fill(fees=None)]
    assert workbench.execution_review(body)["total_cost_base"] is None
    body["fills"] = [fill(currency="GBP")]
    assert workbench.execution_review(body)["total_cost_base"] is None


def test_execution_rejects_future_fills_stale_fx_and_nonfinite_values():
    def calc(row):
        return workbench.execution_review(Execution(record_type="paper", base_currency="USD", fills=[row]).model_dump())
    with pytest.raises(ValueError, match="at/before"):
        calc(fill(decision_at="2026-01-02T00:00:00Z"))
    with pytest.raises(ValueError, match="FX"):
        calc(fill(currency="GBP", fx_to_base=1.3, fx_at="2025-01-01T00:00:00Z"))
    with pytest.raises(ValidationError):
        Execution(record_type="paper", base_currency="USD", fills=[fill(quantity=float("nan"))])
    with pytest.raises(ValidationError):
        Execution(record_type="paper", base_currency="USD", fills=[fill(fees=-1)])


def test_archive_jobs_resume_pinned_versions_after_reload(database):
    for i in range(3):
        store.put("f", "u", str(i), "observation", {"payload": {"value": i}})
    job = archive_jobs.create("f", "u")
    first = archive_jobs.advance("f", "u", job["id"], batch=1)
    assert first["completed"] == 1 and first["status"] == "checkpointed"
    store.put("f", "u", "0", "observation", {"payload": {"value": 99}}, 1)
    assert archive_jobs.list_jobs("f", "u")[0]["completed"] == 1
    done = archive_jobs.advance("f", "u", job["id"], batch=10)
    assert done["status"] == "done" and done["completed"] == 3
    assert all(r["status"] == "intact" for r in done["results"])
    assert archive_jobs.advance("f", "u", job["id"])["completed"] == 3
    assert archive_jobs.list_jobs("other", "u") == []
    with pytest.raises(ValueError, match="not found"):
        archive_jobs.advance("f", "other", job["id"])


def test_bundle_checksum_and_coverage_do_not_overstate_source_quality(database):
    store.put("f", "u", "x", "observation", {"payload": {"value": 1}})
    coverage = workbench.coverage("f", "u")
    assert coverage["captured"] == 1 and coverage["complete_metadata"] == 0
    assert coverage["observations"][0]["integrity"] is True
    bundle = workbench.bundle("f", "u")
    checksum = bundle.pop("sha256")
    assert evidence.digest(bundle) == checksum
    assert workbench.bundle("f", "other")["records"] == []


from api.tests.test_funds import env


def test_workbench_http_validates_versions_and_account_scope(env):
    c=env('analyst');other=env('pm')
    prefix='/api/v1/workflows/workbench'
    body={'title':'Test case','symbol':'AAPL','thesis':'Thesis','invalidation':'Invalidation','expected_version':0}
    saved=c.put(prefix+'/cases/case:http-test',json=body)
    assert saved.status_code==200,saved.text
    assert len(c.get(prefix+'/cases').json()['cases'])==1
    assert other.get(prefix+'/cases').json()['cases']==[]
    assert c.put(prefix+'/cases/case:http-test',json=body).status_code==409
    assert c.put(prefix+'/cases/case:bad',json={**body,'symbol':'bad symbol'}).status_code==422
    assert c.get(prefix+'/replay',params={'cutoff':'2099-01-01T00:00:00Z'}).status_code==422
    assert c.get(prefix+'/coverage').status_code==200
    assert other.get(prefix+'/archive-jobs').json()['jobs']==[]
    c.headers.pop('Authorization')
    assert c.get(prefix+'/cases').status_code==401
