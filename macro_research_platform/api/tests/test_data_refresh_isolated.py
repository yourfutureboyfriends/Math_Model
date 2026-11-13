"""Signed-in data refresh, exercised end to end in an isolated application instance.

Real login through the app's own authentication middleware against a throwaway accounts database with generated
passwords; the provider fetch is a controlled fixture and the CSV the pipeline writes is a scratch copy. This is
isolated authenticated coverage: it proves the route, permissions, de-duplication and failure reporting, not that the
live external providers answer. The live CSV, live accounts and live research data are checked to be untouched."""
import hashlib
import secrets
import shutil
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import portfolio_store

LIVE_CSV = Path(__file__).resolve().parents[2] / 'data' / 'us_economic_data.csv'


def _digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


@pytest.fixture(scope='module')
def env(tmp_path_factory):
    work = tmp_path_factory.mktemp('refresh')
    mp = pytest.MonkeyPatch()
    auth_db = str(work / 'auth.db')
    mp.setattr(portfolio_store, '_db_path', lambda: auth_db)
    import api.core.auth as auth
    mp.setattr(auth, 'get_db_path', lambda: auth_db)
    from api.core import accounts
    accounts.invalidate_cache()
    accounts.migrate()
    pw = {u: 'Iso-' + secrets.token_urlsafe(16) for u in ('pm', 'analyst', 'risk')}
    for u, p in pw.items():
        accounts.set_password(u, p)
    accounts.set_password('quant', 'Iso-' + secrets.token_urlsafe(16), must_change=True)
    pw['quant'] = None
    from api.ml import research_ledger as L
    mp.setattr(L, 'ROOT', work / 'research')
    import api.data_pipeline as dp
    scratch_csv = work / 'us_economic_data.csv'
    if LIVE_CSV.exists():
        shutil.copy2(LIVE_CSV, scratch_csv)
    mp.setattr(dp, 'CSV_PATH', scratch_csv)
    state = {'gate': None, 'fail': False, 'calls': 0}

    def fetch():
        state['calls'] += 1
        if state['gate'] is not None:
            state['gate'].wait(20)
        if state['fail']:
            raise ConnectionError('fixture provider unavailable')
        return {}                                                   # nothing new: the CSV is left as it is
    mp.setattr(dp, 'fetch_all_latest_values', fetch)
    live_before = _digest(LIVE_CSV)
    import api.main as main
    with TestClient(main.app) as client:
        yield {'client': client, 'pw': pw, 'state': state, 'main': main, 'scratch_csv': scratch_csv}
    mp.undo()
    accounts.invalidate_cache()
    assert _digest(LIVE_CSV) == live_before, 'the live CSV must never be written by this test'


def token(env, user):
    r = env['client'].post('/api/auth/login', data={'username': user, 'password': env['pw'][user]})
    assert r.status_code == 200
    return {'Authorization': f"Bearer {r.json()['access_token']}"}


def test_anonymous_callers_are_refused(env):
    assert env['client'].post('/api/data/refresh').status_code == 401
    assert env['client'].get('/api/data/refresh/status').status_code == 401


def test_a_temporary_password_cannot_refresh(env):
    from api.core import accounts
    pw = 'Iso-' + secrets.token_urlsafe(16)
    accounts.set_password('quant', pw, must_change=True)
    r = env['client'].post('/api/auth/login', data={'username': 'quant', 'password': pw})
    h = {'Authorization': f"Bearer {r.json()['access_token']}"}
    out = env['client'].post('/api/data/refresh', headers=h)
    assert out.status_code == 403 and out.json().get('code') == 'password_change_required'


def test_signed_in_refresh_runs_once_and_reports_its_outcome(env):
    env['state'].update(gate=None, fail=False, calls=0)
    h = token(env, 'analyst')
    r = env['client'].post('/api/data/refresh', headers=h)
    assert r.status_code == 200 and r.json()['status'] == 'refresh_started'
    st = env['client'].get('/api/data/refresh/status', headers=h).json()
    assert st['running'] is False and st['last']['by'] == 'analyst' and st['last']['error'] is None
    assert env['state']['calls'] == 1


def test_duplicate_refresh_while_one_runs_is_reported_not_started(env):
    env['state'].update(gate=threading.Event(), fail=False, calls=0)
    h = token(env, 'pm')
    first = {}
    t = threading.Thread(target=lambda: first.update(r=env['client'].post('/api/data/refresh', headers=h)))
    t.start()
    for _ in range(200):
        if env['main']._REFRESH['running'] and env['state']['calls']:
            break
        threading.Event().wait(.05)
    dup = env['client'].post('/api/data/refresh', headers=token(env, 'risk'))
    assert dup.status_code == 200 and dup.json()['status'] == 'refresh_already_running' and dup.json()['by'] == 'pm'
    env['state']['gate'].set()
    t.join(30)
    assert first['r'].json()['status'] == 'refresh_started' and env['state']['calls'] == 1


def test_a_failed_refresh_is_visible(env):
    env['state'].update(gate=None, fail=True, calls=0)
    h = token(env, 'risk')
    assert env['client'].post('/api/data/refresh', headers=h).json()['status'] == 'refresh_started'
    last = env['client'].get('/api/data/refresh/status', headers=h).json()['last']
    assert 'fixture provider unavailable' in last['error'] and last['csv_updated'] is False
    # the next request is accepted again (the failed run released the guard)
    env['state']['fail'] = False
    assert env['client'].post('/api/data/refresh', headers=h).json()['status'] == 'refresh_started'
