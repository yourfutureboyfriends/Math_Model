"""Run with python -m scripts.drill_cpi_workflow. All writable state is disposable."""
import asyncio
import json
import os
import secrets
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import httpx
import numpy as np


def synthetic_events(today):
    rows = []
    for lag in reversed(range(84)):
        index = today.year * 12 + today.month - 2 - lag
        period = f"{index//12:04d}-{index%12+1:02d}"
        index += 1
        rows.append(dict(event="us_cpi", period=period, actual=(lag % 7)/10,
                         date=f"{index//12:04d}-{index%12+1:02d}-10"))
    rows.extend([dict(row, event=domain, actual=row["actual"]*scale) for row in rows
                 for domain, scale in [("us_core_cpi", .8), ("us_payrolls", 100), ("us_unemployment", 2)]])
    return dict(events=rows, hash="synthetic-cpi-drill", version="fixture",
                event_types={"us_cpi": "US CPI"}, assets={}, errors={})


async def dispatch_cpi_job():
    from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from api.ml.inflation_pilot import register_job

    scheduler = AsyncIOScheduler(timezone="UTC")
    completed = asyncio.get_running_loop().create_future()
    def finish(event):
        if event.job_id == "us_cpi_first_print" and not completed.done():
            completed.set_result(event)
    scheduler.add_listener(finish, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED)
    scheduler.start(paused=True)
    try:
        job = register_job(scheduler, 600)
        assert (job.next_run_time.hour, job.next_run_time.minute) == (6, 40)
        assert job.next_run_time.utcoffset() == timedelta(0)
        # Advance the first dispatch only in this disposable scheduler.
        job.modify(next_run_time=datetime.now(timezone.utc))
        scheduler.resume()
        event = await asyncio.wait_for(completed, timeout=60)
        assert event.code == EVENT_JOB_EXECUTED, getattr(event, "exception", event.code)
        assert event.retval == "Issued", event.retval
    finally:
        scheduler.shutdown()
        await asyncio.sleep(0)


async def exercise(phase, work):
    from fastapi import FastAPI
    from api import event_dataset
    from api.core import accounts, access
    from api.ml import backup, inflation_pilot as pilot
    from api.routers import auth, events

    app = FastAPI()
    app.middleware("http")(access.auth_middleware)
    app.include_router(auth.router)
    app.include_router(events.router)
    now = datetime.now(timezone.utc)
    data = synthetic_events(now.astimezone(pilot.NY))
    period = now.astimezone(pilot.NY).strftime("%Y-%m")
    asof = datetime.fromisoformat(data["events"][-1]["date"]).replace(hour=16, tzinfo=timezone.utc) + timedelta(days=1)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return asof.astimezone(tz)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://drill") as client:
        if phase == "issue":
            accounts.migrate()
            for user in ("pm", "analyst"):
                accounts.set_password(user, os.environ["CPI_DRILL_PASSWORD"])
            with patch.object(pilot, "datetime", Clock), patch.object(event_dataset, "dataset", return_value=data):
                await dispatch_cpi_job()
                assert pilot.record(data) == "Already issued"
        async def signin(user):
            r = await client.post("/api/auth/login", json=dict(username=user, password=os.environ["CPI_DRILL_PASSWORD"]))
            r.raise_for_status()
            return {"Authorization": "Bearer " + r.json()["access_token"]}
        headers = await signin("pm")
        other = await signin("analyst")
        prefix = "/api/v1/research/events"
        evidence = await client.get(prefix+"/inflation-evidence", params={"period": period}, headers=headers)
        evidence.raise_for_status()
        artifact = evidence.json()
        assert pilot.forecast(artifact["observations"]) == artifact["forecast"]
        if phase == "issue":
            body = dict(period=period, view=.25, action="hold")
            assert (await client.post(prefix+"/inflation-decision", json=body)).status_code == 401
            first = await client.post(prefix+"/inflation-decision", json=body, headers=headers)
            first.raise_for_status()
            assert (await client.post(prefix+"/inflation-decision", json=body, headers=headers)).json() == first.json()
            later = pilot.next_month(period) + "-10"
            data["events"].append(dict(event="us_cpi", period=period, date=later, actual=.2))
            asof = datetime.fromisoformat(later).replace(hour=16, tzinfo=timezone.utc)+timedelta(days=5)
            with patch.object(pilot, "datetime", Clock):
                pilot.record(data)
            out = backup.create(work/"backups")
            restored = backup.restore(out["path"], work/"restored")
            assert restored["verified"]["ok"]
        with patch.object(event_dataset, "dataset", return_value=data):
            async def summary(user_headers):
                started = perf_counter()
                r = await client.get(prefix+"/summary", headers=user_headers)
                r.raise_for_status()
                assert r.headers["Cache-Control"] == "private, no-store"
                return r.json()["inflation_pilot"], (perf_counter()-started)*1000
            result, _ = await summary(headers)
            assert result["latest_cycle"]["status"] == "Issued"
            challenger = result["issued"]["challenger"]
            assert challenger["status"] == "Issued", challenger["status"]
            assert result["scored"]["challenger_error"] == challenger["estimate"]-result["scored"]["actual"]
            assert abs(result["desk_review"]["house_error"]-.05) < 1e-9
            assert (await summary(other))[0]["desk_review"] is None
            if phase == "restore":
                times = []
                for _ in range(8):
                    batch = await asyncio.gather(*(summary(headers) for _ in range(8)))
                    times.extend(t for _, t in batch)
                print(json.dumps(dict(requests=len(times), concurrency=8, p50_ms=np.percentile(times,50),
                                      p95_ms=np.percentile(times,95))))
                snapshot = pilot.ledger.ROOT/"snapshots"/(artifact["digest"]+".json")
                snapshot.write_text("[]")
                assert (await client.get(prefix+"/inflation-evidence", params={"period":period}, headers=headers)).status_code == 503
        print(phase + " passed")


def main():
    if not __debug__:
        raise RuntimeError("The drill requires assertions enabled")
    if len(sys.argv) == 3:
        phase, work = sys.argv[1], Path(sys.argv[2]).resolve()
        roots = {"issue": work/"research", "restore": work/"restored"/"research"}
        if (phase not in roots or not (work/".cpi-drill").is_file()
                or os.environ.get("ML_RESEARCH_ROOT") != str(roots[phase])
                or os.environ.get("DATABASE_URL") != f"sqlite:///{work/'app.db'}"):
            raise ValueError("Child phase requires an isolated drill workspace")
        asyncio.run(exercise(phase, work))
        return
    with TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        (work/".cpi-drill").touch()
        env = dict(os.environ, DATABASE_URL=f"sqlite:///{work/'app.db'}",
                   CPI_DRILL_PASSWORD=secrets.token_urlsafe(24), MACRO_TEST_OFFLINE="1", MACRO_NO_BACKGROUND="1")
        for phase, root in [("issue", work/"research"), ("restore", work/"restored"/"research")]:
            subprocess.run([sys.executable, "-m", "scripts.drill_cpi_workflow", phase, str(work)],
                           env=dict(env, ML_RESEARCH_ROOT=str(root)), check=True)


if __name__ == "__main__":
    main()
