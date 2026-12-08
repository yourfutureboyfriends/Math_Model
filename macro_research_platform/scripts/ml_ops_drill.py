#!/usr/bin/env python3
"""Isolated operations drill for the ML platform. Never touches live accounts, ledgers, campaigns or serving state.

    python scripts/ml_ops_drill.py [--workdir DIR] [--port 8020]

It creates a scratch environment (its own app database with disposable accounts and generated passwords, its own
research root seeded with clearly labelled SYNTHETIC evidence), then against real API processes started on spare
ports it checks: readiness, authentication and roles, job execution, cancellation of the whole process group, worker
loss and restart recovery, stale-transition conflicts, invalid input, clean shutdown, consistent backup, restoration
into a fresh environment, that the restored API reads and uses the restored state, and artifact-integrity detection.
Results are written to <workdir>/drill_report.json. Exit code 0 only if every check passed.
"""
import argparse
import json
import os
import secrets
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
PY = next((str(p) for p in (PROJECT / '.venv/bin/python', PROJECT.parent / '.venv/bin/python') if p.exists()), sys.executable)
RESULTS = []


def check(name, ok, detail=''):
    RESULTS.append({'check': name, 'passed': bool(ok), 'detail': detail})
    print(('PASS ' if ok else 'FAIL ') + name + (f' — {detail}' if detail else ''), flush=True)
    return ok


def env_for(work, research, port):
    return {**os.environ, 'DATABASE_URL': f'sqlite:///{work / "app.db"}', 'ML_RESEARCH_ROOT': str(research),
            'MACRO_NO_BACKGROUND': '1', 'ML_JOB_SUPERVISOR': '1', 'ML_JOB_TEST_KINDS': '1', 'RUNTIME_API_PORT': str(port),
            'MACRO_TEST_OFFLINE': '1', 'PYTHONPATH': str(PROJECT)}


SEED = r'''
import json, os, sys
from datetime import datetime, timezone
from api.core import accounts
accounts.migrate()
pw = json.loads(sys.argv[1])
for user, password in pw.items():
    accounts.set_password(user, password)
from api.ml import campaigns, jobs, research_ledger as L, factor_serving, forecast_contract as FC
from api.ml.tasks import TASKS
# SYNTHETIC evidence, labelled as such in every record. It lives only in this drill's research root.
models = [{'mean': [0.]*7, 'scale': [1.]*7, 'coef': [0.]*7, 'intercept': 0.},
          {'mean': [0.]*8, 'scale': [1.]*8, 'coef': [0.]*8, 'intercept': 0.}]
task = TASKS['recession_12m']
for cid in ('synthdrill0001', 'synthdrill0002'):
    L.append('candidate', cid, {'specification': {'features': task.features, 'task': 'recession_12m', 'factor': 'synthetic/drill',
             'known_after': task.known_after, 'sources': [], 'synthetic': True}, 'models': models, 'model_digest': L.digest(models),
             'enrolled_month': '2025-01', 'stage': 'shadow', 'horizon': 2, 'input_snapshot': L.snapshot({'synthetic': 'drill'})})
now = datetime(2025, 3, 3, tzinfo=timezone.utc)
for m in range(4, 12):
    origin = f'2025-{m:02d}'
    L.append('forecast', f'synthdrill0001:{origin}', {'candidate_id': 'synthdrill0001', 'task': 'recession_12m', 'origin': origin,
             'issued_at': f'2025-{m-1:02d}-20T00:00:00+00:00', 'as_of': f'2025-{m-2:02d}', 'known_after': task.known_after,
             'baseline': .5, 'challenger': .4, 'label_set': [0, 1], 'target_schema': FC.target_version(), 'model_digest': L.digest(models)})
c = campaigns.open_campaign('SYNTHETIC drill campaign', ['recession_12m'], 'pm', final_months=6, now=now)
campaigns.register_candidate(c['campaign_id'], 'synthdrill0001', 'pm', now=now)
campaigns.seal(c['campaign_id'], 'pm')
# A consumed evaluation reservation: reserved, then its queued job cancelled after the cohort was marked read.
with campaigns.connect() as db:
    db.execute("INSERT INTO operations(op_key,campaign_id,eval_index,state,owner,requested_by,created_at,updated_at,read_at) VALUES(?,?,?,?,?,?,?,?,?)",
               ('drillop1', c['campaign_id'], 1, 'read', 'drill-worker', 'pm', now.isoformat(), now.isoformat(), now.isoformat()))
    db.execute("UPDATE campaigns SET state='evaluating' WHERE id=?", (c['campaign_id'],))
a = campaigns.claim_alpha('promotion:factor-promotion:recession_12m', 'synthdrill0002', 'synthetic-evidence-1', .05, lambda x: {'status': 'failed', 'note': 'SYNTHETIC'})
with factor_serving.connect() as db:
    db.execute("INSERT INTO pointer VALUES('recession_12m','synthdrill0002',1,?, 'pm', '2025-03-03T00:00:00+00:00','SYNTHETIC drill pointer',NULL)", (L.digest(models),))
    db.execute("INSERT INTO history(task,action,candidate_id,previous,version,by,at,reason) VALUES('recession_12m','promote','synthdrill0002','native:recession_12m:champion',1,'pm','2025-03-03T00:00:00+00:00','SYNTHETIC')")
done = jobs.submit('test_quick', 'pm', {'n': 1})['job']
print(json.dumps({'campaign': c['campaign_id'], 'alpha': a['alpha'], 'queued_job': done['id']}))
'''


def start_api(env, port, log):
    proc = subprocess.Popen([PY, '-m', 'uvicorn', 'api.main:socket_app', '--host', '127.0.0.1', '--port', str(port)], cwd=PROJECT,
                            env=env, stdout=open(log, 'ab'), stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.time() + 180
    while time.time() < deadline:
        if proc.poll() is not None:
            return proc, False
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=3) as r:
                if r.status == 200:
                    return proc, True
        except OSError:
            pass
        time.sleep(1)
    return proc, False


def call(port, method, path, token=None, body=None, form=None):
    data, headers = None, {}
    if body is not None:
        data, headers['Content-Type'] = json.dumps(body).encode(), 'application/json'
    if form is not None:
        data, headers['Content-Type'] = urllib.parse.urlencode(form).encode(), 'application/x-www-form-urlencoded'
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(f'http://127.0.0.1:{port}{path}', data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b'null')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b'null')
        except ValueError:
            return e.code, None


def login(port, user, pw):
    s, b = call(port, 'POST', '/api/auth/login', form={'username': user, 'password': pw})
    return b.get('access_token') if s == 200 else None


def wait_job(port, token, jid, states, timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        s, j = call(port, 'GET', f'/api/v1/ml/jobs/{jid}', token)
        if s == 200 and j['state'] in states:
            return j
        time.sleep(1)
    return call(port, 'GET', f'/api/v1/ml/jobs/{jid}', token)[1]


def alive(pid):
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        out = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()
        return bool(out) and not out.startswith('Z')
    except (FileNotFoundError, PermissionError):
        # PID existence was verified; without process state, count it as present.
        return True


def graceful(proc, log):
    """SIGTERM, then judge by uvicorn's own shutdown log (it re-raises the handled signal, so the status is -15)."""
    before = Path(log).read_text(errors='replace').count('Application shutdown complete')
    code = stop(proc)
    after = Path(log).read_text(errors='replace').count('Application shutdown complete')
    return code in (0, -signal.SIGTERM) and after > before, code


def stop(proc, sig=signal.SIGTERM):
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        pass
    try:
        return proc.wait(30)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        return proc.wait(10)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workdir', default=str(PROJECT / 'data' / 'drills' / time.strftime('%Y%m%dT%H%M%S')))
    ap.add_argument('--port', type=int, default=8020)
    a = ap.parse_args()
    work = Path(a.workdir).resolve()
    work.mkdir(parents=True, exist_ok=False)
    research = work / 'research'
    port, port2 = a.port, a.port + 1
    pw = {u: 'Drill-' + secrets.token_urlsafe(18) for u in ('pm', 'analyst', 'risk')}
    (work / 'drill_credentials.json').write_text(json.dumps(pw))  # disposable, scratch-only accounts
    os.chmod(work / 'drill_credentials.json', 0o600)
    env = env_for(work, research, port)

    seed = subprocess.run([PY, '-c', SEED, json.dumps(pw)], cwd=PROJECT, env=env, capture_output=True, text=True)
    if not check('seed isolated environment (synthetic evidence)', seed.returncode == 0, seed.stderr[-400:] if seed.returncode else ''):
        return finish(work)
    seeded = json.loads(seed.stdout.strip().splitlines()[-1])

    api, ready = start_api(env, port, work / 'api.log')
    if not check('startup and readiness (/api/health)', ready):
        return finish(work)
    pm, analyst = login(port, 'pm', pw['pm']), login(port, 'analyst', pw['analyst'])
    check('sign-in with disposable accounts', bool(pm and analyst))
    check('anonymous read rejected', call(port, 'GET', '/api/v1/ml/jobs')[0] == 401)
    check('member read allowed', call(port, 'GET', '/api/v1/ml/jobs', analyst)[0] == 200)
    check('analyst cannot submit a pm-only job', call(port, 'POST', '/api/v1/ml/jobs', analyst, {'kind': 'test_quick', 'config': {'n': 2}})[0] == 403)
    s, b = call(port, 'POST', '/api/v1/ml/jobs', pm, {'kind': 'rm_rf', 'config': {}})
    check('invalid job kind is a 400 with a reason', s == 400 and 'Unknown job kind' in str(b))
    j = wait_job(port, pm, seeded['queued_job'], ('completed', 'failed'))
    check('queued job executes through the supervisor', j and j['state'] == 'completed', j and j['state'])

    s, b = call(port, 'POST', '/api/v1/ml/jobs', pm, {'kind': 'test_sleep', 'config': {'seconds': 60}})
    sleeper = b['job']['id']
    running = wait_job(port, pm, sleeper, ('running',), 30)
    marker = research / f'{sleeper}.grandchild'
    deadline = time.time() + 20
    while not marker.exists() and time.time() < deadline:
        time.sleep(.5)
    grandchild = int(marker.read_text()) if marker.exists() else None
    check('analyst cannot cancel another owner\'s job', call(port, 'POST', f'/api/v1/ml/jobs/{sleeper}/cancel', analyst)[0] == 403)
    call(port, 'POST', f'/api/v1/ml/jobs/{sleeper}/cancel', pm)
    done = wait_job(port, pm, sleeper, ('cancelled', 'failed'), 30)
    time.sleep(2)
    check('cancellation stops the job and its whole process group', done['state'] == 'cancelled' and grandchild and not alive(grandchild)
          and not alive(running.get('pid') or 0), f"state {done['state']}, grandchild alive {grandchild and alive(grandchild)}")

    s, b = call(port, 'POST', '/api/v1/ml/lifecycle/transition', pm, {'identity': 'factor:synthdrill0001', 'action': 'promote',
                                                                     'expected': {'incumbent': 'native:recession_12m:network', 'version': 7}})
    s2, ledger_before = call(port, 'GET', '/api/v1/ml/factor-discovery', pm)
    check('stale transition returns 409', s == 409, str(b)[:120])
    check('stale transition recorded nothing', 'transition' not in ledger_before['ledger']['counts'])

    # The job must outlive the 45 s lease (else its original worker legitimately finishes it) but stay under the
    # test kind's 60 s timeout.
    s, b = call(port, 'POST', '/api/v1/ml/jobs', pm, {'kind': 'test_sleep', 'config': {'seconds': 52}})
    victim = b['job']['id']
    deadline, first = time.time() + 30, {}
    while time.time() < deadline and not first.get('pid'):
        first = wait_job(port, pm, victim, ('running',), 5)
        time.sleep(.5)
    orphan = first.get('pid')
    stop(api, signal.SIGKILL)  # crash: the API dies without shutting its supervisor down
    check('worker survives the crashed API (orphan before recovery)', bool(orphan) and alive(orphan))
    t0 = time.time()
    api, ready = start_api(env, port, work / 'api.log')
    check('restart after crash', ready)
    pm = login(port, 'pm', pw['pm'])
    recovered = wait_job(port, pm, victim, ('completed', 'failed', 'interrupted'), 240)
    events = [e for e in recovered.get('events', []) if e['state']]
    check('crashed worker recovered: orphan killed, job retried and completed',
          recovered['state'] == 'completed' and recovered['attempts'] == 2 and not alive(orphan),
          f"state {recovered['state']} attempts {recovered['attempts']} recovery {round(time.time() - t0)}s; " + ' → '.join(e['state'] for e in events))

    ok, code = graceful(api, work / 'api.log')
    check('clean shutdown on SIGTERM (lifespan shutdown completed)', ok, f'exit status {code}')
    time.sleep(1)
    try:
        urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=2)
        check('port released after shutdown', False)
    except OSError:
        check('port released after shutdown', True)

    bk = subprocess.run([PY, '-m', 'api.ml.backup', 'create', '--dest', str(work / 'backups'), '--root', str(research)],
                        cwd=PROJECT, env=env, capture_output=True, text=True)
    check('consistent backup created', bk.returncode == 0, bk.stderr[-300:])
    backup_dir = json.loads(bk.stdout)['path'] if bk.returncode == 0 else None
    vr = subprocess.run([PY, '-m', 'api.ml.backup', 'verify', backup_dir], cwd=PROJECT, env=env, capture_output=True, text=True)
    check('backup verifies (checksums, integrity_check, row counts)', vr.returncode == 0 and json.loads(vr.stdout)['ok'])
    manifest = json.loads((Path(backup_dir) / 'manifest.json').read_text())
    check('backup excludes credentials and accounts', not any('.env' in k or 'accounts' in k for k in manifest['files'])
          and all('users' not in m.get('tables', {}) for m in manifest['files'].values()))
    restored = work / 'restored'
    rr = subprocess.run([PY, '-m', 'api.ml.backup', 'restore', backup_dir, str(restored)], cwd=PROJECT, env=env, capture_output=True, text=True)
    check('restore into a fresh directory', rr.returncode == 0, rr.stderr[-300:])
    refuse = subprocess.run([PY, '-m', 'api.ml.backup', 'restore', backup_dir, str(restored)], cwd=PROJECT, env=env, capture_output=True, text=True)
    check('restore refuses a non-empty target', refuse.returncode != 0 and 'not empty' in refuse.stderr)

    # A fresh application database for the restored environment: new disposable accounts, restored ML tables.
    env2 = {**env_for(restored, restored / 'research', port2)}
    seed2 = subprocess.run([PY, '-c', 'import json,sys\nfrom api.core import accounts\naccounts.migrate()\n'
                            'for u,p in json.loads(sys.argv[1]).items(): accounts.set_password(u,p)', json.dumps(pw)],
                           cwd=PROJECT, env=env2, capture_output=True, text=True)
    check('fresh accounts for the restored environment', seed2.returncode == 0, seed2.stderr[-300:])
    api2, ready = start_api(env2, port2, work / 'api_restored.log')
    check('restored environment starts', ready)
    pm2 = login(port2, 'pm', pw['pm'])
    s, camp = call(port2, 'GET', f"/api/v1/ml/campaigns/{seeded['campaign']}", pm2)
    check('restored campaign state, restriction and consumed budget', s == 200 and camp['state'] == 'evaluating' and camp['restricted']
          and camp['remaining']['evaluations'] == 0 and any(o['state'] == 'read' for o in camp['operations']),
          f"state {camp.get('state')} remaining {camp.get('remaining')}")
    check('restored frozen definitions', camp.get('frozen_digest') and camp.get('policy_version') == 'factor-promotion-v2')
    check('restored campaign allocation', len(camp.get('alpha_allocation', [])) == 1)
    s, serving = call(port2, 'GET', '/api/v1/ml/serving', pm2)
    check('restored serving pointer and rollback history', serving['pointers']['recession_12m']['candidate_id'] == 'synthdrill0002'
          and len(serving['history']) == 1)
    s, js = call(port2, 'GET', '/api/v1/ml/jobs?limit=20', pm2)
    states = {j['id']: (j['state'], j['owner']) for j in js['jobs']}
    check('restored job history and ownership', states.get(victim) == ('completed', 'pm') and states.get(sleeper) == ('cancelled', 'pm'))
    s, disc = call(port2, 'GET', '/api/v1/ml/factor-discovery', pm2)
    counts = disc['ledger']['counts']
    check('restored immutable evidence', counts.get('candidate') == 2 and counts.get('forecast') == 8 and counts.get('campaign_sealed') == 1, str(counts))
    s, b = call(port2, 'POST', '/api/v1/ml/jobs', pm2, {'kind': 'artifact_verify', 'config': {}})
    vj = wait_job(port2, pm2, b['job']['id'], ('completed', 'failed'))
    check('restored artifacts verify through the restored application', vj['state'] == 'completed' and vj['result']['ok'], str(vj.get('result'))[:160])
    snap = next((restored / 'research' / 'snapshots').glob('*.json'))
    snap.write_text('{"tampered": true}')
    s, b = call(port2, 'POST', '/api/v1/ml/jobs', pm2, {'kind': 'artifact_verify', 'config': {}})
    vj = wait_job(port2, pm2, b['job']['id'], ('completed', 'failed'))
    check('artifact corruption is detected', vj['state'] == 'completed' and snap.stem in vj['result']['corrupt'])
    (Path(backup_dir) / 'research' / 'ledger.sqlite').write_bytes(b'corrupted')
    vr = subprocess.run([PY, '-m', 'api.ml.backup', 'verify', backup_dir], cwd=PROJECT, env=env, capture_output=True, text=True)
    check('tampered backup fails verification', vr.returncode != 0)
    check('restored environment shuts down cleanly', graceful(api2, work / 'api_restored.log')[0])
    return finish(work)


def finish(work):
    ok = all(r['passed'] for r in RESULTS)
    (work / 'drill_report.json').write_text(json.dumps({'passed': ok, 'checks': RESULTS, 'workdir': str(work),
                                                         'note': 'Isolated scratch environment with SYNTHETIC evidence.'}, indent=2))
    print(f"\n{sum(r['passed'] for r in RESULTS)}/{len(RESULTS)} checks passed · report {work / 'drill_report.json'}")
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
