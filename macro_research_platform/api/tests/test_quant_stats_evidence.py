"""Statistics convention (api/quant/robust.py ↔ codelab.metrics), evidence categories, versioned paper records,
corrections, retention and reproduction checks. Expected values are computed independently in each test."""
import json
import math
import sqlite3
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest


@pytest.fixture()
def zero_rf(monkeypatch):
    from api.quant import rates
    monkeypatch.setattr(rates, "daily", lambda idx, ccy="USD": pd.Series(0.0, index=pd.DatetimeIndex(pd.to_datetime(list(idx)))))


@pytest.fixture()
def const_rf(monkeypatch):
    from api.quant import rates
    monkeypatch.setattr(rates, "daily", lambda idx, ccy="USD": pd.Series(0.0001, index=pd.DatetimeIndex(pd.to_datetime(list(idx)))))


def bdays(n, start="2015-01-01"):
    return [d.strftime("%Y-%m-%d") for d in pd.bdate_range(start, periods=n)]


# ── statistics ───────────────────────────────────────────────────────────────
def test_missing_returns_are_dropped_not_zero_filled(zero_rf):
    from api.quant import robust
    rng = np.random.default_rng(1)
    r = rng.normal(0.001, 0.01, 300)
    d = bdays(300)
    r_nan = r.copy()
    r_nan[[10, 50, 51]] = np.nan
    r_nan[200] = np.inf
    m = robust.metrics(r_nan, d)
    keep = np.isfinite(r_nan)
    assert m["observations"] == 296 and m["missing"] == 4
    assert m["total_return"] is None and m["cagr"] is None and m["max_drawdown"] is None and "unknown return" in m["reason"]
    assert m["chained_observed_return"] == pytest.approx(round(float(np.prod(1 + r[keep]) - 1), 4))
    sd = r[keep].std(ddof=1)
    assert m["sharpe"] == pytest.approx(round(r[keep].mean() / sd * math.sqrt(252), 3))
    assert m["sharpe"] != pytest.approx(round(np.where(keep, r_nan, 0).mean() / np.where(keep, r_nan, 0).std(ddof=1) * math.sqrt(252), 3))
    assert m["vol"] == pytest.approx(round(sd * math.sqrt(252), 4))


def test_sortino_uses_downside_deviation_over_all_observations(zero_rf):
    from api.quant import codelab, robust
    r = np.array([0.01, -0.02, 0.015, -0.005, 0.0] * 10)
    d = bdays(r.size)
    dd = math.sqrt(np.mean(np.minimum(r, 0) ** 2))
    expected = round(r.mean() / dd * math.sqrt(252), 3)
    assert robust.metrics(r, d)["sortino"] == pytest.approx(expected)
    s = pd.Series(r, index=pd.DatetimeIndex(d))
    assert codelab.metrics(s, pd.Series(0.0, index=s.index))["sortino"] == pytest.approx(expected)


def test_excess_returns_and_rate_alignment(const_rf):
    from api.quant import robust
    rng = np.random.default_rng(2)
    r = rng.normal(0.0005, 0.01, 400)
    m = robust.metrics(r, bdays(400))
    ex = r - 0.0001
    assert m["sharpe"] == pytest.approx(round(ex.mean() / ex.std(ddof=1) * math.sqrt(252), 3))
    assert m["t_stat"] == pytest.approx(round(ex.mean() / (ex.std(ddof=1) / math.sqrt(400)), 2))
    assert m["cash_rate"] == pytest.approx(round(0.0001 * 252, 4))


def test_is_oos_uses_the_headline_excess_basis(const_rf):
    from api.quant import robust
    rng = np.random.default_rng(3)
    r = rng.normal(0.0004, 0.01, 1000)
    o = robust.is_oos(r, bdays(1000))
    a, b = r[:700] - 0.0001, r[700:] - 0.0001
    assert o["is_sharpe"] == pytest.approx(round(a.mean() / a.std(ddof=1) * math.sqrt(252), 3))
    assert o["oos_sharpe"] == pytest.approx(round(b.mean() / b.std(ddof=1) * math.sqrt(252), 3))
    assert "chronological split" in o["basis"]


@pytest.mark.parametrize("series,why", [([], "fewer than two"), ([0.01], "fewer than two"),
                                         ([0.01, 0.02, -0.01], "at least 20"), ([0.001] * 60, "constant")])
def test_empty_short_and_constant_series(zero_rf, series, why):
    from api.quant import robust
    m = robust.metrics(np.array(series, float), bdays(len(series)))
    assert m["sharpe"] is None and m["sortino"] is None and why in m["reason"]
    if len(series) >= 2:
        assert m["total_return"] == pytest.approx(round(float(np.prod(1 + np.array(series)) - 1), 4))


def test_pathological_total_loss_and_calendar_annualisation(zero_rf):
    from api.quant import robust
    r = np.r_[np.full(30, 0.01), -1.0, np.zeros(5)]
    m = robust.metrics(r, bdays(r.size))
    assert m["cagr"] == -1.0 and m["max_drawdown"] == -1.0
    days365 = [(date(2020, 1, 1) + timedelta(days=i)).isoformat() for i in range(730)]
    assert robust.periods_per_year(days365) == pytest.approx(729 / ((date(2021, 12, 30) - date(2020, 1, 1)).days / 365.25))
    assert robust.periods_per_year(bdays(500)) == 252.0


def test_benchmark_alignment_uses_jointly_observed_days(zero_rf):
    from api.quant import robust
    rng = np.random.default_rng(4)
    b = rng.normal(0.0004, 0.01, 300)
    r = 0.5 * b + rng.normal(0, 0.002, 300)
    b2 = b.copy()
    b2[::7] = np.nan
    v = robust.vs_benchmark(r, b2, {}, {}, bdays(300))
    ok = np.isfinite(b2)
    beta = np.cov(r[ok], b[ok])[0, 1] / b[ok].var(ddof=1)
    assert v["beta"] == pytest.approx(round(beta, 3)) and v["observations"] == int(ok.sum())


def test_bootstrap_ignores_missing_values(zero_rf):
    from api.quant import robust
    rng = np.random.default_rng(5)
    r = rng.normal(0.0005, 0.01, 500)
    with_nan = np.r_[r[:250], [np.nan] * 40, r[250:]]
    assert robust.block_bootstrap(with_nan) == robust.block_bootstrap(r)


def test_engine_and_server_metrics_agree_with_missing_values(zero_rf):
    from api.quant import codelab, robust
    rng = np.random.default_rng(6)
    d = bdays(800)
    r = rng.normal(0.0004, 0.011, 800)
    r[[3, 400]] = np.nan
    a = codelab.metrics(pd.Series(r, index=pd.DatetimeIndex(d)), pd.Series(0.0, index=pd.DatetimeIndex(d)))
    b = robust.metrics(r, d)
    for k in ("cagr", "vol", "sharpe", "sortino", "max_drawdown", "observations", "missing"):
        assert a[k] == pytest.approx(b[k], abs=2e-3), k


# ── evidence: prospective paper records ─────────────────────────────────────
@pytest.fixture()
def store(tmp_path, monkeypatch):
    from api.quant import store as S
    db = tmp_path / "app.db"

    def conn():
        c = sqlite3.connect(db)
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(S, "_conn", conn)
    monkeypatch.setattr(S, "_ready", False)
    return S


def _dep(S, spec=None, sid=7, name="Trend"):
    d = S.deploy("quant", name, spec or {"kind": "code", "name": name, "code": "x = 1"}, "2026-11-02", 1e6, sid,
                 {"pending": True}, "macro", engine_version="codelab:test")
    c = S._conn()                                         # frozen on 2026-11-02, before the fixtures' decisions
    c.execute("UPDATE quant_deployments SET created_at = '2026-11-02T20:00:00+00:00' WHERE id = ?", (d["id"],))
    c.commit()
    return S.get_deployment(d["id"])


def test_deployments_are_versioned_and_specs_immutable(store):
    a = _dep(store)
    b = _dep(store, {"kind": "code", "name": "Trend", "code": "x = 2"})
    c = _dep(store, {"kind": "code", "name": "Trend", "code": "x = 2"})
    assert (a["version"], b["version"], c["version"]) == (1, 2, 3)
    assert b["supersedes"] == a["id"] and a["spec_hash"] != b["spec_hash"] == c["spec_hash"]
    assert not any(n.startswith("update_spec") or n == "update_deployment" for n in dir(store))   # no mutation path
    assert store.set_handoff(a["id"], {"mode": "paper_simulation"}) and not store.set_handoff(a["id"], {"mode": "x"})
    assert store.get_deployment(a["id"])["handoff"] == {"mode": "paper_simulation"}


def test_prospective_record_is_not_changed_by_later_backtest_reruns(store, tmp_path, monkeypatch):
    from api.quant import evidence, proof
    today = date.today()
    d1, d2 = (today - timedelta(days=2)).isoformat(), (today - timedelta(days=1)).isoformat()
    dep = store.deploy("quant", "vrp", {"kind": "library", "library": "vrp"}, (today - timedelta(days=3)).isoformat(), 1e6,
                       None, {}, "macro", engine_version="codelab:test")
    d0 = (today - timedelta(days=3)).isoformat()
    store.log_decision(dep["id"], d0, {"SPY": 1.0}, dep["spec_hash"], "codelab:test", f"{d0}T21:30:00+00:00")
    store.log_decision(dep["id"], d1, {"SPY": 1.0}, dep["spec_hash"], "codelab:test", f"{d1}T21:30:00+00:00")
    store.append_live(dep["id"], [(d1, 0.01, 0.01), (d2, -0.002, -0.002)],
                      {"spec_hash": dep["spec_hash"], "engine_version": "codelab:test", "data_last": d2, "execution": "next open"},
                      {d1: d0, d2: d1})
    lib = tmp_path / "processed" / "quant" / "library"
    lib.mkdir(parents=True)
    (tmp_path / "processed" / "quant" / "proof").mkdir(parents=True)
    monkeypatch.setattr(proof, "ROOT", tmp_path / "processed")
    monkeypatch.setattr(proof, "WATCH", tmp_path / "processed" / "quant" / "proof" / "watch.json")
    proof.watch_add("vrp", (today - timedelta(days=3)).isoformat(), "test")

    def rerun(ret):
        (lib / "vrp.json").write_text(json.dumps({"dates": [d1, d2], "returns": [ret, ret], "benchmark": [0.0, 0.0],
                                                  "evaluated_at": today.isoformat()}))
    rerun(0.05)
    before_p, before_f = proof.prospective_record(), proof.forward_record()
    rerun(-0.05)                                                  # a later re-run with revised data / code
    after_p, after_f = proof.prospective_record(), proof.forward_record()
    assert before_f[0]["return"] != after_f[0]["return"]                      # retrospective moves
    assert before_f[0]["evidence"]["category"] == "retrospective_post_freeze"
    assert before_p == after_p and after_p[0]["prospective_return"] == pytest.approx(1.01 * 0.998 - 1)
    ev = after_p[0]["evidence"]
    assert ev["category"] == "prospective_paper" and ev["prospective_observations"] == 2 and ev["late_results"] == 0
    assert evidence.CATEGORIES["broker_execution"]["limitations"]


def _meta(dep):
    return {"spec_hash": dep["spec_hash"], "engine_version": "codelab:test", "deployed_created_at": dep["created_at"]}


def test_recording_within_four_days_is_not_enough(store):
    """No decision logged at the time → retrospective, however quickly the day was written; legacy rows likewise."""
    from api.quant import evidence
    dep = _dep(store)
    store.append_live(dep["id"], [("2026-11-04", 0.01, 0.01)], _meta(dep), {"2026-11-04": "2026-11-03"},
                      now="2026-11-04T22:00:00+00:00")
    c = store._conn()
    c.execute("INSERT INTO paper_daily (deployment_id, date, ret, ret_usd, recorded_at) VALUES (?,?,?,?,?)",
              (dep["id"], "2026-11-03", 0.0, 0.0, "2026-11-04T00:00:00+00:00"))
    c.commit()
    rows = store.live_rows(dep["id"])
    ev = evidence.paper(dep["deployed_at"], rows, ["2026-11-03", "2026-11-04", "2026-11-05"], today=date(2026, 11, 6))
    assert ev["prospective_observations"] == 0 and ev["retrospective_observations"] == 1 and ev["legacy_unbound"] == 1
    assert ev["missing_dates"] == ["2026-11-05"]
    r = next(x for x in rows if x["date"] == "2026-11-04")
    assert r["evidence"] == "retrospective_reconstruction" and r["recording_lag_days"] == 0 and r["decision_timely"] == 0


def test_timely_decision_recorded_late_stays_prospective_with_late_result(store):
    from api.quant import evidence
    dep = _dep(store)
    store.log_decision(dep["id"], "2026-11-03", {"SPY": 1.0}, dep["spec_hash"], "e", "2026-11-03T21:30:00+00:00")
    store.append_live(dep["id"], [("2026-11-04", 0.01, 0.01)], _meta(dep), {"2026-11-04": "2026-11-03"},
                      now="2026-11-20T09:00:00+00:00")
    r = store.live_rows(dep["id"])[0]
    assert r["evidence"] == "prospective_paper" and r["decision_timely"] == 1 and r["recording_lag_days"] == 16
    ev = evidence.paper(dep["deployed_at"], [r], today=date(2026, 11, 20))
    assert ev["prospective_observations"] == 1 and ev["late_results"] == 1


def test_late_decision_recorded_immediately_is_retrospective(store):
    dep = _dep(store)
    # the decision for 2026-11-04 was only computed during that session (after 00:00 UTC on the session date)
    store.log_decision(dep["id"], "2026-11-03", {"SPY": 1.0}, dep["spec_hash"], "e", "2026-11-04T15:00:00+00:00")
    store.append_live(dep["id"], [("2026-11-04", 0.01, 0.01)], _meta(dep), {"2026-11-04": "2026-11-03"},
                      now="2026-11-04T22:00:00+00:00")
    r = store.live_rows(dep["id"])[0]
    assert r["recording_lag_days"] == 0 and r["evidence"] == "retrospective_reconstruction" and "not before" in r["evidence_reason"]


def test_decision_by_another_spec_or_before_freeze_is_not_prospective(store):
    from api.quant import evidence
    dep = _dep(store)
    other = evidence.classify_day("2026-11-04", "2026-11-03", {"recorded_at": "2026-11-03T21:00", "spec_hash": "zzz"},
                                  dep["spec_hash"], dep["created_at"])
    assert other["evidence"] == "retrospective_reconstruction"
    early = evidence.classify_day("2026-11-04", "2026-11-03", {"recorded_at": "2000-01-01T00:00", "spec_hash": dep["spec_hash"]},
                                  dep["spec_hash"], dep["created_at"])
    assert early["evidence"] == "retrospective_reconstruction"


def test_restart_catch_up_does_not_make_reconstructed_days_prospective(store):
    from api.quant import trader
    dep = _dep(store)
    dep = {**dep, "deployed_at": "2026-11-02"}
    dates = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]
    r = np.array([0.0, 0.01, 0.02, -0.01, 0.003])
    mask = np.array([d > dep["deployed_at"] for d in dates])
    # only one decision was captured at the time (the book was opened on the evening of the 3rd); the server was then
    # down until the 6th, when a catch-up run reconstructs the 4th and 5th
    store.log_decision(dep["id"], "2026-11-03", {"SPY": 1.0}, dep["spec_hash"], "e", "2026-11-03T21:30:00+00:00")
    trader._frozen_live(dep, dates, r, r, mask, {"engine_version": "e"})
    rows = {x["date"]: x for x in store.live_rows(dep["id"])}
    assert rows["2026-11-04"]["evidence"] == "prospective_paper"
    assert rows["2026-11-03"]["evidence"] == rows["2026-11-05"]["evidence"] == "retrospective_reconstruction"
    trader._log_decision(dep, dates, {"positions": [{"symbol": "SPY", "target_weight": 1.0}]})   # the catch-up's own decision
    assert "2026-11-06" in store.decisions(dep["id"])                                              # only for the NEXT session


def test_revised_input_data_preserves_record_and_classification(store):
    from api.quant import trader
    dep = {**_dep(store), "deployed_at": "2026-11-02"}
    dates = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"]
    store.log_decision(dep["id"], "2026-11-02", {"SPY": 1.0}, dep["spec_hash"], "e", "2026-11-02T21:30:00+00:00")
    mask = np.array([d > dep["deployed_at"] for d in dates])
    trader._frozen_live(dep, dates, np.array([0.0, 0.01, 0.02, 0.0]), np.array([0.0, 0.01, 0.02, 0.0]), mask, {})
    before = store.live_rows(dep["id"])
    revised = np.array([0.0, 0.05, 0.02, 0.0])
    trader._frozen_live(dep, dates, revised, revised, mask, {})
    after = store.live_rows(dep["id"])
    assert before == after and after[0]["evidence"] == "prospective_paper" and after[0]["ret"] == pytest.approx(0.01)
    assert store.corrections(dep["id"])[0]["recomputed_ret"] == pytest.approx(0.05)


def test_recomputed_differences_are_logged_not_overwritten(store):
    from api.quant import trader
    dep = _dep(store)
    dates = ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"]
    r = np.array([0.0, 0.01, 0.02, 0.005])
    mask = np.array([d > dep["deployed_at"] for d in dates])
    trader._frozen_live(dep, dates, r, r, mask, {"engine_version": "codelab:test"})
    revised = r.copy()
    revised[1] = 0.03                                             # a data revision changes a recorded day
    out_d, out_r, _, n_rev, prov = trader._frozen_live(dep, dates, revised, revised, mask, {"engine_version": "codelab:test2"})
    assert n_rev == 1 and out_r[0] == pytest.approx(0.01)        # the record keeps what was recorded
    cor = store.corrections(dep["id"])
    assert len(cor) == 1 and cor[0]["recorded_ret"] == pytest.approx(0.01) and cor[0]["recomputed_ret"] == pytest.approx(0.03)
    trader._frozen_live(dep, dates, revised, revised, mask, {})  # seen again: logged once
    assert len(store.corrections(dep["id"])) == 1
    rows = store.live_rows(dep["id"])
    assert rows[0]["spec_hash"] == dep["spec_hash"] and rows[0]["decided_at"] == "2026-11-02"
    assert rows[0]["engine_version"] == "codelab:test" and "paper simulation" in rows[0]["execution"]


# ── retention ───────────────────────────────────────────────────────────────
def _res(i):
    return {"dates": ["2024-01-02"], "returns": [0.001 * i], "metrics": {}, "provenance": {"code_hash": f"h{i}"}}


def test_pruning_keeps_pinned_and_protected_results_and_the_registry(store, monkeypatch):
    monkeypatch.setattr(store, "RESULTS_KEEP", 2)
    ids = [store.save_result("quant", f"r{i}", _res(i))["id"] for i in range(2)]
    store.pin_result("quant", ids[0], True)
    ids.append(store.save_result("quant", "r2", _res(2))["id"])
    store.register_code_run("quant", "fam", {"code_hash": "h0", "costs": {}}, {"sharpe": 1.0})
    dep = _dep(store)
    c = store._conn()
    c.execute("UPDATE quant_deployments SET result_id = ? WHERE id = ?", (ids[1], dep["id"]))
    c.commit()
    for i in range(3, 6):
        store.save_result("quant", f"r{i}", _res(i))
    kept = {r["id"] for r in store.list_results("quant")}
    assert ids[0] in kept and ids[1] in kept and ids[2] not in kept
    with pytest.raises(PermissionError):
        store.delete_result("quant", ids[1])                     # a deployment relies on it
    with pytest.raises(PermissionError):
        store.delete_result("quant", ids[0])                     # pinned
    assert store.experiment_audit("quant")["families"][0]["runs"] == 1      # the trial ledger is untouched


def test_reproduction_check_distinguishes_identical_and_revised_inputs(store):
    import hashlib
    from api.quant import bundle

    class D:
        def __init__(self, inputs):
            self.provenance = {"data_inputs": inputs}
    code = "UNIVERSE = ['SPY']"
    prov = {"code_hash": hashlib.sha256(code.encode()).hexdigest()[:16], "engine_version": "e",
            "data_inputs": {"scheme": "inputs-2", "close": "a", "open": "b", "rates": "c"},
            "data_request": {"universe": ["SPY"], "start": "2020-01-01"}}
    rid = store.save_result("quant", "r", {"dates": [], "returns": [], "provenance": prov}, code=code)["id"]
    same = bundle.reproduce_check("quant", rid, loader=lambda q: D({"scheme": "inputs-2", "close": "a", "open": "b", "rates": "c"}))
    assert same["status"] == "identical_inputs" and same["code_identical"] and same["snapshot_stored"] is False
    rev = bundle.reproduce_check("quant", rid, loader=lambda q: D({"scheme": "inputs-2", "close": "Z", "open": "b", "rates": "c"}))
    assert rev["status"] == "inputs_changed" and rev["changed"] == ["close"]

    def fail(q):
        raise OSError("offline")
    assert bundle.reproduce_check("quant", rid, loader=fail)["status"] == "cannot_verify"
    assert bundle.reproduce_check("other", rid) is None


def test_input_hashes_distinguish_missing_from_zero():
    from api.quant import codeserver
    a = pd.DataFrame({"X": [1.0, np.nan, 2.0]}, index=pd.bdate_range("2024-01-01", periods=3))
    b = a.fillna(0.0)
    assert codeserver.hash_frame(a) != codeserver.hash_frame(b) and codeserver.hash_frame(a) == codeserver.hash_frame(a.copy())


def test_gaps_elapsed_time_and_irregular_intervals(zero_rf):
    """Independent fixture: leading / trailing gaps are outside the record; CAGR uses calendar time between the first
    and last observation (not the observation count); a return spanning a week is flagged as multi-period."""
    from api.quant import robust
    d = ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-11", "2024-01-12"] + bdays(30, "2024-01-15")
    r = [np.nan, 0.01] + [0.002] * (len(d) - 3) + [np.nan]          # NaN at both ends only
    m = robust.metrics(np.array(r), d)
    obs = np.array(r[1:-1])
    years = (date.fromisoformat(d[-2]) - date.fromisoformat(d[1])).days / 365.25
    assert m["missing"] == 0 and m["observations"] == len(obs)
    assert m["cagr"] == pytest.approx(round(float(np.prod(1 + obs) ** (1 / years) - 1), 4))
    assert m["irregular_intervals"] == 1                             # 2024-01-04 → 2024-01-11


def test_internal_gap_makes_drawdown_unknown_and_engine_agrees(zero_rf):
    from api.quant import codelab, robust
    d = bdays(40)
    r = np.full(40, 0.001)
    r[20] = np.nan
    a = codelab.metrics(pd.Series(r, index=pd.DatetimeIndex(d)), pd.Series(0.0, index=pd.DatetimeIndex(d)))
    b = robust.metrics(r, d)
    assert a["max_drawdown"] is None and b["max_drawdown"] is None and a["missing"] == b["missing"] == 1
    assert a["chained_observed_return"] == pytest.approx(b["chained_observed_return"])
