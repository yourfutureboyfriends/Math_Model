#!/usr/bin/env python3
"""Native-fit operating scenarios against an isolated instance prepared by scripts/ml_load_probe.py.

    python scripts/ml_fit_scenarios.py --workdir DIR [--port 8031]

Uses DIR's scratch app database, accounts and research root (never the live ones). Checks, in order:
  warm start      published results are served at once after a restart and no fit is queued;
  duplicates      concurrent operator refreshes produce one job;
  cancellation    cancelling a running fit stops its process and keeps the last valid results;
  restart         killing the API during a fit: the orphaned worker is stopped on restart and the job is retried and
                  completes once, publishing a result;
Writes DIR/scenarios.json; exit code 0 only if every check passed.
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ml_load_probe import PY, PROJECT, http  # noqa: E402

RESULTS = []


def check(name, ok, detail=''):
    RESULTS.append({'check': name, 'passed': bool(ok), 'detail': detail})
    print(('PASS ' if ok else 'FAIL ') + name + (f' — {detail}' if detail else ''), flush=True)


def j(port, path, token, method='GET', body=None):
    import urllib.request
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f'http://127.0.0.1:{port}{path}', data=data, method=method,
                                 headers={'Authorization': 'Bearer ' + token, **({'Content-Type': 'application/json'} if data else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b'null')
    except Exception as e:  # noqa: BLE001
        code = getattr(e, 'code', 0)
        try:
            return code, json.loads(e.read() or b'null')
        except Exception:  # noqa: BLE001
            return code, None


def start(work, port, label):
    env = {**os.environ, 'DATABASE_URL': f'sqlite:///{work / "app.db"}', 'ML_RESEARCH_ROOT': str(work / 'research'),
           'MACRO_NO_BACKGROUND': '1', 'ML_JOB_SUPERVISOR': '1', 'ML_SCHEDULES': '0', 'MACRO_TEST_OFFLINE': '1',
           'RUNTIME_API_PORT': str(port), 'PYTHONPATH': str(PROJECT)}
    proc = subprocess.Popen([PY, '-m', 'uvicorn', 'api.main:socket_app', '--host', '127.0.0.1', '--port', str(port)], cwd=PROJECT,
                            env=env, stdout=open(work / f'api_{label}.log', 'ab'), stderr=subprocess.STDOUT, start_new_session=True)
    t = time.time()
    while time.time() - t < 180:
        if http(port, '/api/health', timeout=3)[0] == 200:
            return proc, round(time.time() - t, 1)
        time.sleep(.5)
    return proc, None


def stop(proc, sig=signal.SIGTERM):
    try:
        os.kill(proc.pid, sig) if sig == signal.SIGKILL else os.killpg(proc.pid, sig)
        proc.wait(40)
    except Exception:  # noqa: BLE001
        pass


def login(port, work, user):
    pw = json.loads((work / 'probe_credentials.json').read_text())[user]
    import urllib.parse
    s, _, b = http(port, '/api/auth/login', method='POST', form={'username': user, 'password': pw})
    return json.loads(b)['access_token']


def wait(port, tok, jid, states, timeout):
    t = time.time()
    while time.time() - t < timeout:
        s, job = j(port, f'/api/v1/ml/jobs/{jid}', tok)
        if s == 200 and job['state'] in states:
            return job
        time.sleep(1)
    return j(port, f'/api/v1/ml/jobs/{jid}', tok)[1]


def native_jobs(port, tok):
    return j(port, '/api/v1/ml/jobs?kind=native_fit&limit=50', tok)[1]['jobs']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workdir', required=True)
    ap.add_argument('--port', type=int, default=8031)
    ap.add_argument('--only', choices=('restart',), help='run only the restart scenario (needs results already published)')
    a = ap.parse_args()
    work, port = Path(a.workdir).resolve(), a.port
    import psutil

    if a.only == 'restart':
        api, _ = start(work, port, 'warm')
        an, pm = login(port, work, 'analyst'), login(port, work, 'pm')
        return restart(api, work, port, pm)
    # 1. warm start
    api, ready = start(work, port, 'warm')
    check('warm start: API ready without waiting on any fit', ready is not None and ready < 60, f'{ready}s')
    an, pm = login(port, work, 'analyst'), login(port, work, 'pm')
    before = len(native_jobs(port, pm))
    s, _, body = http(port, '/api/v1/ml/tasks/recession_12m', an)
    d = json.loads(body)
    check('warm start: published result served at once', s == 200 and d.get('available') and d['freshness']['state'] == 'fresh',
          f"state {d.get('freshness', {}).get('state')} cutoff {d.get('freshness', {}).get('info_cutoff')}")
    time.sleep(70)                                        # the post-restart warm-up fires at +60 s
    check('warm start: no fit queued when every result is fresh', len(native_jobs(port, pm)) == before)

    # 2. duplicate operator refreshes
    out = []
    ts = [threading.Thread(target=lambda: out.append(j(port, '/api/v1/ml/tasks/refresh', pm, 'POST'))) for _ in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    ids = {b['job']['id'] for s, b in out if s == 200}
    check('duplicates: 6 concurrent refreshes → one job', len(ids) == 1 and sum(b['created'] for s, b in out if s == 200) == 1,
          f'{len(ids)} job id(s), statuses {[s for s, _ in out]}')
    s, _ = j(port, '/api/v1/ml/tasks/refresh', an, 'POST')
    check('duplicates: an analyst cannot start a refit', s == 403, f'status {s}')

    # 3. cancellation of the running refresh
    jid = ids.pop()
    job = wait(port, pm, jid, ('running',), 120)
    time.sleep(8)
    pid = job.get('pid')
    s, _, prior = http(port, '/api/v1/ml/tasks/oil_up_3m', an)
    prior_digest = json.loads(prior)['freshness']['digest']
    j(port, f'/api/v1/ml/jobs/{jid}/cancel', pm, 'POST')
    job = wait(port, pm, jid, ('cancelled', 'failed', 'completed'), 90)
    gone = pid is None or not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    check('cancellation: job cancelled and its worker stopped', job['state'] == 'cancelled' and gone, f"{job['state']}, pid {pid} gone={gone}")
    s, _, after = http(port, '/api/v1/ml/tasks/oil_up_3m', an)
    a2 = json.loads(after)
    check('cancellation: last valid result still served', a2.get('available') and a2['freshness']['state'] == 'fresh',
          f"digest unchanged={a2['freshness']['digest'] == prior_digest}")

    return restart(api, work, port, pm)


def restart(api, work, port, pm):
    import psutil
    # 4. API killed during a full six-task fit (minutes long, so the worker is still busy when its lease expires)
    s, b = j(port, '/api/v1/ml/jobs', pm, 'POST', {'kind': 'native_fit', 'config': {}})
    jid = b['job']['id']
    job = wait(port, pm, jid, ('running',), 120)
    time.sleep(20)
    orphan = job.get('pid')
    os.kill(api.pid, signal.SIGKILL)                       # the API dies; its worker (own session) is orphaned
    api.wait(20)
    alive = orphan and psutil.pid_exists(orphan)
    api, ready = start(work, port, 'restart')
    pm = login(port, work, 'pm')
    job = wait(port, pm, jid, ('completed', 'failed', 'interrupted'), 600)
    orphan_gone = not orphan or not psutil.pid_exists(orphan) or psutil.Process(orphan).status() == psutil.STATUS_ZOMBIE
    ev = [e['message'] for e in j(port, f'/api/v1/ml/jobs/{jid}', pm)[1].get('events', [])]
    check('restart: orphaned worker stopped, job retried and completed once',
          job['state'] == 'completed' and job['attempts'] == 2 and orphan_gone,
          f"state {job['state']} attempts {job['attempts']} orphan alive after kill={alive} stopped={orphan_gone}; events {ev[-4:]}")
    s, _, body = http(port, '/api/v1/ml/tasks/unemployment_up_6m', login(port, work, 'analyst'))
    d = json.loads(body)
    check('restart: the retried fit published the served result', d['freshness'].get('job_id') == jid, d['freshness'].get('job_id'))
    stop(api)
    (work / 'scenarios.json').write_text(json.dumps(RESULTS, indent=2))
    print(f"{sum(r['passed'] for r in RESULTS)}/{len(RESULTS)} scenario checks passed")
    sys.exit(0 if all(r['passed'] for r in RESULTS) else 1)


if __name__ == '__main__':
    main()
