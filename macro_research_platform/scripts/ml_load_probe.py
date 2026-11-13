#!/usr/bin/env python3
"""Measure API responsiveness while the native ML models are fitted — in an isolated instance only.

    python scripts/ml_load_probe.py --workdir DIR [--port 8030] [--readers 4] [--cap 900] [--label before]

Starts `api.main:socket_app` on a spare port with its own app database (disposable accounts with generated
passwords), its own empty research root, and no live accounts or research evidence. Shared read-only inputs (the
FRED/feature caches under data/processed) are read as the live app reads them. The run:

1. idle baseline: readers hammer the endpoints before any fit starts;
2. fit phase: the post-restart warm-up (and an explicit task request) start the native fit; readers keep going
   until every task reports ready or the cap is reached;
3. CPU and resident memory of the API process and of its child processes are sampled every second.

Writes <workdir>/probe_<label>.json with per-endpoint p50/p95/max latency, error counts, sample counts, durations,
hardware and resource samples. It never touches the user's running server.
"""
import argparse
import json
import os
import platform
import secrets
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
PY = next((str(p) for p in (PROJECT / '.venv/bin/python', PROJECT.parent / '.venv/bin/python') if p.exists()), sys.executable)
ENDPOINTS = {'health': '/api/health', 'task_list': '/api/v1/ml/tasks', 'task_result': '/api/v1/ml/tasks/recession_12m',
             'job_status': '/api/v1/ml/jobs?limit=5', 'ops_health': '/api/v1/ml/ops/health'}
SEED = r'''
import json, sys
from api.core import accounts
accounts.migrate()
for user, password in json.loads(sys.argv[1]).items():
    accounts.set_password(user, password)
'''


def http(port, path, token=None, method='GET', form=None, timeout=60):
    data, headers = None, {}
    if form is not None:
        data, headers['Content-Type'] = urllib.parse.urlencode(form).encode(), 'application/x-www-form-urlencoded'
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(f'http://127.0.0.1:{port}{path}', data=data, headers=headers, method=method)
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return r.status, (time.perf_counter() - t) * 1000, body
    except urllib.error.HTTPError as e:
        return e.code, (time.perf_counter() - t) * 1000, e.read()
    except Exception as e:  # noqa: BLE001 — a timeout or reset is an error sample
        return 0, (time.perf_counter() - t) * 1000, str(e).encode()


def pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 1) if xs else None


def summarise(samples):
    out = {}
    for name in ENDPOINTS:
        s = [x for x in samples if x['endpoint'] == name]
        lat = [x['ms'] for x in s]
        out[name] = {'n': len(s), 'errors': sum(1 for x in s if x['status'] == 0 or x['status'] >= 500),
                     'p50_ms': pct(lat, .5), 'p95_ms': pct(lat, .95), 'max_ms': round(max(lat), 1) if lat else None}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workdir', required=True)
    ap.add_argument('--port', type=int, default=8030)
    ap.add_argument('--readers', type=int, default=4)
    ap.add_argument('--idle', type=int, default=30)
    ap.add_argument('--cap', type=int, default=900)
    ap.add_argument('--label', default='run')
    ap.add_argument('--keep', action='store_true', help='reuse an existing workdir (warm start)')
    a = ap.parse_args()
    import psutil
    work = Path(a.workdir).resolve()
    work.mkdir(parents=True, exist_ok=a.keep)
    cred = work / 'probe_credentials.json'
    if a.keep and cred.exists():
        pw = json.loads(cred.read_text())
    else:
        pw = {'analyst': 'Probe-' + secrets.token_urlsafe(18), 'pm': 'Probe-' + secrets.token_urlsafe(18)}
        cred.write_text(json.dumps(pw)); os.chmod(cred, 0o600)
    env = {**os.environ, 'DATABASE_URL': f'sqlite:///{work / "app.db"}', 'ML_RESEARCH_ROOT': str(work / 'research'),
           'MACRO_NO_BACKGROUND': '1', 'ML_JOB_SUPERVISOR': '1', 'ML_SCHEDULES': '0', 'MACRO_TEST_OFFLINE': '1',
           'RUNTIME_API_PORT': str(a.port), 'PYTHONPATH': str(PROJECT)}
    if not (a.keep and (work / 'app.db').exists()):
        subprocess.run([PY, '-c', SEED, json.dumps(pw)], cwd=PROJECT, env=env, check=True, capture_output=True)
    log = work / f'api_{a.label}.log'
    t_start = time.time()
    api = subprocess.Popen([PY, '-m', 'uvicorn', 'api.main:socket_app', '--host', '127.0.0.1', '--port', str(a.port)], cwd=PROJECT,
                           env=env, stdout=open(log, 'ab'), stderr=subprocess.STDOUT, start_new_session=True)
    ready_s = None
    while time.time() - t_start < 180:
        if http(a.port, '/api/health', timeout=3)[0] == 200:
            ready_s = round(time.time() - t_start, 1)
            break
        time.sleep(0.5)
    report = {'label': a.label, 'hardware': {'cpu': platform.processor() or platform.machine(), 'logical_cpus': os.cpu_count(),
              'memory_gb': round(psutil.virtual_memory().total / 1024 ** 3, 1), 'os': platform.platform()},
              'readers': a.readers, 'endpoints': ENDPOINTS, 'startup_ready_s': ready_s}
    try:
        if ready_s is None:
            report['error'] = 'API did not become ready'
            return report
        token = json.loads(http(a.port, '/api/auth/login', method='POST', form={'username': 'analyst', 'password': pw['analyst']})[2])['access_token']
        samples, stop, phase = [], threading.Event(), {'name': 'idle'}

        def reader(i):
            names = list(ENDPOINTS)
            k = i
            while not stop.is_set():
                name = names[k % len(names)]; k += 1
                s, ms, _ = http(a.port, ENDPOINTS[name], token)
                samples.append({'endpoint': name, 'status': s, 'ms': ms, 'phase': phase['name'], 't': time.time()})
        res, proc = [], psutil.Process(api.pid)

        def sampler():
            proc.cpu_percent(None)
            kids = {}
            while not stop.is_set():
                time.sleep(1)
                try:
                    me = proc.cpu_percent(None); rss = proc.memory_info().rss
                    ch_cpu, ch_rss = 0.0, 0
                    for c in proc.children(recursive=True):
                        try:
                            if c.pid not in kids:
                                kids[c.pid] = c; c.cpu_percent(None)
                            ch_cpu += kids[c.pid].cpu_percent(None); ch_rss += c.memory_info().rss
                        except psutil.Error:
                            pass
                    res.append({'t': time.time(), 'phase': phase['name'], 'api_cpu': me, 'api_rss_mb': rss / 2 ** 20,
                                'children_cpu': ch_cpu, 'children_rss_mb': ch_rss / 2 ** 20})
                except psutil.Error:
                    pass
        threads = [threading.Thread(target=reader, args=(i,), daemon=True) for i in range(a.readers)] + [threading.Thread(target=sampler, daemon=True)]
        for t in threads:
            t.start()
        time.sleep(a.idle)
        phase['name'] = 'fit'
        fit_start = time.time()
        first = http(a.port, ENDPOINTS['task_result'], token)  # a page opening the task (starts or queues the fit)
        report['first_task_request'] = {'status': first[0], 'ms': round(first[1], 1), 'body': first[2][:300].decode(errors='replace')}
        done_at = None
        while time.time() - fit_start < a.cap:
            s, _, body = http(a.port, ENDPOINTS['task_list'], token)
            if s == 200:
                tasks = json.loads(body)['tasks']
                if tasks and all(t.get('ready') for t in tasks):
                    done_at = time.time(); break
            time.sleep(3)
        stop.set()
        for t in threads:
            t.join(70)
        report['fit_seconds'] = round(done_at - fit_start, 1) if done_at else None
        report['fit_completed'] = done_at is not None
        report['fit_phase_seconds'] = round((done_at or time.time()) - fit_start, 1)
        report['idle_seconds'] = a.idle
        report['latency'] = {p: summarise([x for x in samples if x['phase'] == p]) for p in ('idle', 'fit')}
        for p in ('idle', 'fit'):
            r = [x for x in res if x['phase'] == p]
            report.setdefault('resources', {})[p] = {
                'api_cpu_pct_p50': pct([x['api_cpu'] for x in r], .5), 'api_cpu_pct_max': pct([x['api_cpu'] for x in r], 1),
                'api_rss_mb_max': pct([x['api_rss_mb'] for x in r], 1), 'children_cpu_pct_max': pct([x['children_cpu'] for x in r], 1),
                'children_rss_mb_max': pct([x['children_rss_mb'] for x in r], 1), 'samples': len(r)}
        report['total_requests'] = len(samples)
        report['error_rate'] = round(sum(1 for x in samples if x['status'] == 0 or x['status'] >= 500) / max(1, len(samples)), 4)
        return report
    finally:
        try:
            os.killpg(api.pid, 15); api.wait(30)
        except Exception:  # noqa: BLE001
            try:
                os.killpg(api.pid, 9)
            except Exception:  # noqa: BLE001
                pass
        (work / f'probe_{a.label}.json').write_text(json.dumps(report, indent=2))
        print(json.dumps({k: report.get(k) for k in ('label', 'startup_ready_s', 'fit_seconds', 'error_rate', 'latency')}, indent=1))


if __name__ == '__main__':
    main()
