"""Sandbox wall-clock deadline, independent of the API process (api/quant/sandbox.py). Uses Docker (skipped without
it) and synthetic prices; the strategy never terminates on purpose."""
import os
import subprocess
import sys
import textwrap
import threading
import time
import uuid

import numpy as np
import pandas as pd
import pytest

SPIN = 'UNIVERSE = ["SPY", "TLT"]\nSTART = "2020-01-02"\n\n\ndef strategy(data):\n    while True:\n        pass\n'
DEADLINE = 12


def _docker_ok():
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=15).returncode == 0
    except Exception:                                         # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _docker_ok(), reason="needs Docker")


@pytest.fixture(autouse=True)
def docker_now():
    """Docker checked again right before each test: it can be up at collection and paused (Docker Desktop's resource
    saver) or asleep with the Mac by the time a test runs — then the test is skipped, not failed."""
    if not _docker_ok():
        pytest.skip("Docker stopped before this test ran")


def _panel(symbols, start=None, end=None, **_):
    idx = pd.bdate_range("2019-01-01", "2021-12-31")
    syms = list(dict.fromkeys(symbols))
    close = pd.DataFrame(100.0, index=idx, columns=syms)
    return {"close": close, "open": close, "high": close, "low": close, "volume": close * 0 + 1e6}, []


def _containers(job_id):
    out = subprocess.run(["docker", "ps", "--filter", f"label=macro.quant.sandbox.job={job_id}", "--format", "{{.Names}}"],
                         capture_output=True, text=True, timeout=20).stdout.split()
    return out


class Job:
    def __init__(self):
        self.id = "test-" + uuid.uuid4().hex[:8]
        self.cancelled = False

    def progress(self, m):
        pass


@pytest.fixture()
def sbx(monkeypatch):
    from api.quant import data as qdata, sandbox
    monkeypatch.setattr(qdata, "panel", _panel)
    monkeypatch.setenv("QUANT_SANDBOX_DEADLINE_S", str(DEADLINE))
    if not sandbox.docker_status(refresh=True)["docker"]:
        pytest.skip("sandbox image unavailable")
    return sandbox


def test_non_terminating_strategy_times_out_at_the_deadline(sbx):
    job = Job()
    t0 = time.time()
    with pytest.raises(sbx.SandboxError, match="Timed out"):
        sbx.run(SPIN, None, job)
    assert time.time() - t0 < DEADLINE + 20
    assert _containers(job.id) == []


def test_cancellation_stops_the_container(sbx):
    job = Job()
    threading.Timer(4, lambda: setattr(job, "cancelled", True)).start()
    t0 = time.time()
    with pytest.raises(sbx.SandboxError, match="Cancelled"):
        sbx.run(SPIN, None, job)
    assert time.time() - t0 < 15 and _containers(job.id) == []


def test_container_stops_by_itself_when_the_api_process_dies(tmp_path):
    """The parent process is killed (SIGKILL) while its container runs; nothing restarts or reconciles — the container
    must still be gone within the declared deadline."""
    jid = "orphan-" + uuid.uuid4().hex[:8]
    script = tmp_path / "parent.py"
    script.write_text(textwrap.dedent(f"""
        import os, sys
        sys.path.insert(0, {os.getcwd()!r})
        os.environ["QUANT_SANDBOX_DEADLINE_S"] = "{DEADLINE}"
        import pandas as pd
        from api.quant import data as qdata, sandbox
        def panel(symbols, start=None, end=None, **_):
            idx = pd.bdate_range("2019-01-01", "2021-12-31")
            c = pd.DataFrame(100.0, index=idx, columns=list(dict.fromkeys(symbols)))
            return {{"close": c, "open": c, "high": c, "low": c, "volume": c * 0 + 1e6}}, []
        qdata.panel = panel
        class J:
            id = {jid!r}; cancelled = False
            def progress(self, m): print(m, flush=True)
        sandbox.run({SPIN!r}, None, J())
    """))
    p = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         env={**os.environ, "MACRO_TEST_OFFLINE": "1"})
    t0 = time.time()
    while not _containers(jid) and time.time() - t0 < 60:
        time.sleep(0.5)
    assert _containers(jid), "the container never started"
    started = time.time()
    p.kill()                                                 # the "API" dies; no restart, no reconciliation
    p.wait()
    while _containers(jid) and time.time() - started < DEADLINE + 30:
        time.sleep(1)
    assert _containers(jid) == []
    assert time.time() - started <= DEADLINE + 30


def test_restart_reconciliation_kills_only_owned_containers(sbx):
    owned_job, stranger = "recon-" + uuid.uuid4().hex[:6], "qsbx-unlabelled-" + uuid.uuid4().hex[:6]
    name = "qsbx-" + uuid.uuid4().hex[:12]
    base = ["docker", "run", "-d", "--rm", "--network", "none", "--entrypoint", "sleep"]
    subprocess.run(base[:4] + ["--name", name, *sbx._labels(owned_job, 600)] + base[4:] + [sbx.IMAGE, "600"],
                   capture_output=True, timeout=60, check=True)
    subprocess.run(base[:4] + ["--name", stranger] + base[4:] + [sbx.IMAGE, "600"], capture_output=True, timeout=60, check=True)
    try:
        # the job ended (its API died, recovery marked it interrupted): the owned container is killed, the other is not
        found = sbx.reconcile_containers(job_state=lambda jid: "interrupted" if jid == owned_job else None)
        assert any(f["container"] == name and f["killed"] for f in found)
        assert not any(f.get("container") == stranger for f in found)
        time.sleep(2)
        names = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
        assert name not in names and stranger in names
        # past its deadline: killed even when its job is still listed as running
        name2 = "qsbx-" + uuid.uuid4().hex[:12]
        subprocess.run(base[:4] + ["--name", name2, *sbx._labels("still-running", 1)] + base[4:] + [sbx.IMAGE, "600"],
                       capture_output=True, timeout=60, check=True)
        time.sleep(2)
        found = sbx.reconcile_containers(job_state=lambda jid: "running")
        assert any(f["container"] == name2 and f["reason"] == "past its wall-clock deadline" for f in found)
    finally:
        subprocess.run(["docker", "kill", stranger], capture_output=True, timeout=20)
