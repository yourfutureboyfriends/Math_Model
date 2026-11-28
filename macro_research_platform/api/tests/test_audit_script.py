"""The accuracy audit itself (scripts/audit_accuracy.py): measuring a three-stage DCF where the norms apply, retrying
a 504 and a stale copy once, and recording why a missing close was missing."""
import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def audit():
    spec = importlib.util.spec_from_file_location("audit_accuracy", ROOT / "scripts" / "audit_accuracy.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_three_stage_dcf_is_measured_after_the_explicit_years(audit):
    proj = [{"pv": 100.0, "discount_factor": 0.9 ** (k + 1), "ebit": 50.0 + k} for k in range(30)]
    v = {"method": "three_stage", "assumptions": {"years": 10}, "projection": proj, "pv_terminal": 500.0,
         "enterprise_value": 3500.0, "terminal_share": 500 / 3500, "implied_ev_ebit_exit": 6.0}
    share, exit_mult, note = audit._dcf_horizon_share(v)
    assert share == pytest.approx((20 * 100 + 500) / 3500)                 # years 11-30 and the terminal value
    assert exit_mult == pytest.approx((2500 / 0.9 ** 10) / 60.0) and "after year 10 of 30" in note
    two = {"method": "two_stage", "terminal_share": 0.7, "implied_ev_ebit_exit": 15.0, "projection": proj[:10]}
    assert audit._dcf_horizon_share(two)[:2] == (0.7, 15.0)                # as reported


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_api_retries_a_504_and_a_stale_copy_once(audit, monkeypatch):
    answers = [urllib.error.HTTPError("u", 504, "slow", {}, None), {"rows": [], "stale": True}, {"rows": [1]}]
    naps = []

    def urlopen(req, timeout=None):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return _Resp(json.dumps(a).encode())
    monkeypatch.setattr(audit.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(audit.time, "sleep", naps.append)
    assert audit.api("/x") == {"rows": [1]} and naps == [45, 20] and not answers
    answers[:] = [urllib.error.HTTPError("u", 500, "boom", {}, None)]
    with pytest.raises(urllib.error.HTTPError):                              # other errors aren't retried
        audit.api("/x")


def test_a_missing_close_says_what_we_had(audit, monkeypatch):
    monkeypatch.setattr(audit, "api", lambda path, **k: {"rows": [{"date": "2026-11-26", "close": 1.0}], "stale": True,
                                                          "stale_age_s": 7200, "source": "Yahoo Finance"})
    assert audit.ours_on("^N225", "2026-11-27") is None
    assert audit._HP_SEEN["^N225"] == "our latest bar 2026-11-26, a stale copy 7200s old, source Yahoo Finance"
