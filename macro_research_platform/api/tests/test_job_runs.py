"""Scheduled jobs record their runs: ok, warned (logged a warning while running) or error (raised)."""
import asyncio
import logging

import pytest

from api import job_runs as J


class FakeScheduler:
    running = False

    def __init__(self):
        self.jobs = {}

    def add_job(self, func=None, trigger=None, id=None, **kw):
        self.jobs[id] = func


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "STATE", tmp_path / "runs.json")
    monkeypatch.setattr(J, "_runs", {})
    yield


def test_outcomes_are_recorded_for_positional_and_keyword_funcs():
    s = FakeScheduler()
    J.instrument(s)
    log = logging.getLogger("some.module")

    def ok():
        return 1

    def warns():
        log.warning("upstream refused: HTTP 403")

    def fails():
        raise RuntimeError("boom")
    s.add_job(ok, "cron", id="a")
    s.add_job(func=warns, trigger="cron", id="b")
    s.add_job(fails, "cron", id="c")
    assert s.jobs["a"]() == 1
    s.jobs["b"]()
    with pytest.raises(RuntimeError):
        s.jobs["c"]()
    st = {r["id"]: r for r in J.status()["jobs"]}
    assert st["a"]["outcome"] == "ok" and st["a"]["last_success"]
    assert st["b"]["outcome"] == "warned" and "HTTP 403" in st["b"]["messages"][0]
    assert st["c"]["outcome"] == "error" and st["c"]["messages"][0] == "RuntimeError: boom" and st["c"]["failures_in_row"] == 1
    assert [r["id"] for r in J.status()["jobs"]][:2] == ["c", "b"]      # worst first
    assert J.STATE.exists()                                              # a change of outcome is saved at once


def test_async_jobs_and_recovery():
    s = FakeScheduler()
    J.instrument(s)
    state = {"fail": True}

    async def job():
        if state["fail"]:
            raise ValueError("x")
    s.add_job(job, "interval", id="d")
    with pytest.raises(ValueError):
        asyncio.run(s.jobs["d"]())
    state["fail"] = False
    asyncio.run(s.jobs["d"]())
    r = {r["id"]: r for r in J.status()["jobs"]}["d"]
    assert r["outcome"] == "ok" and r["failures_in_row"] == 0 and r["runs"] == 2 and "messages" not in r


def test_warnings_outside_a_job_are_not_attributed():
    s = FakeScheduler()
    J.instrument(s)
    s.add_job(lambda: None, "cron", id="e")
    logging.getLogger("x").warning("not in a job")
    s.jobs["e"]()
    assert {r["id"]: r for r in J.status()["jobs"]}["e"]["outcome"] == "ok"


def test_yfinance_internal_noise_does_not_mark_a_job_warned():
    s = FakeScheduler()
    J.instrument(s)

    def job():
        logging.getLogger("yfinance").error("$INF1T.TL: possibly delisted; no earnings dates found")
    s.add_job(job, "cron", id="f")
    s.jobs["f"]()
    assert {r["id"]: r for r in J.status()["jobs"]}["f"]["outcome"] == "ok"
