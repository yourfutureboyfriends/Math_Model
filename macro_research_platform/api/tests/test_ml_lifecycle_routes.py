"""Authenticated route checks for the ML lifecycle and factor-discovery endpoints.

Real login through the app's own auth middleware against a throwaway accounts DB, so no production
credential is used or invented. The research ledger, the native registry read and the discovery worker
are all redirected, so these tests neither write live evidence nor spawn a real research run.
"""
import pytest
from fastapi.testclient import TestClient

from api import portfolio_store

PW = {u: f"Test-{u.title()}-Pass-2026!" for u in ("admin", "pm", "analyst", "risk", "quant")}

NATIVE_REGISTRY = {
    'stages': [
        {'task': 'oil_up_3m', 'model': 'champion', 'model_name': 'Champion', 'stage': 'production',
         'gate': None, 'live_months': 1},
        {'task': 'oil_up_3m', 'model': 'network', 'model_name': 'Network', 'stage': 'shadow',
         'gate': 'eligible', 'live_months': 1},
    ],
    'promotions': [],
}


def _engine_conn():
    """A throwaway stand-in for the native engine's tables, so a route test never touches
    api/macro_terminal.db. `engine.demote` stays real: only its connection is replaced."""
    import sqlite3
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    c.execute('CREATE TABLE ml_promotions (task TEXT PRIMARY KEY, model TEXT, approved_by TEXT,'
              ' approved_at TEXT, note TEXT, model_version TEXT)')
    c.execute('CREATE TABLE ml_forecasts (task TEXT, model TEXT, month TEXT, probability REAL, logged_at TEXT)')
    return c


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("db") / "auth.db")
    mp = pytest.MonkeyPatch()
    mp.setattr(portfolio_store, "_db_path", lambda: path)
    import api.core.auth as auth
    mp.setattr(auth, "get_db_path", lambda: path)
    from api.core import accounts
    accounts.invalidate_cache()
    accounts.migrate()
    for u, pw in PW.items():
        accounts.set_password(u, pw)

    from api.ml import research_ledger as L
    from api.ml import autonomous, engine, factor_discovery
    scratch = tmp_path_factory.mktemp("ledger")
    mp.setattr(L, 'ROOT', scratch)
    mp.setattr(factor_discovery, 'REPORT', scratch / 'report.json')
    mp.setattr(engine, 'registry', lambda: NATIVE_REGISTRY)
    mp.setattr(engine, '_init', lambda: None)
    mp.setattr(engine, '_conn', _engine_conn)
    mp.setattr(autonomous, 'runtime_directory', lambda: scratch / 'absent')
    mp.setattr(autonomous, 'served', lambda task: None)
    # Never spawn a real research worker from a route test.
    mp.setattr(factor_discovery, 'request', lambda shadow_only=False, owner='scheduler', source='schedule': {'queued': True, 'shadow_only': shadow_only})

    from api.main import app
    with TestClient(app) as c:
        yield c
    mp.undo()
    accounts.invalidate_cache()


def headers(client, user):
    token = client.post("/api/auth/login", data={"username": user, "password": PW[user]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_all_three_routes_refuse_an_anonymous_caller(client):
    assert client.get("/api/v1/ml/lifecycle").status_code == 401
    assert client.get("/api/v1/ml/factor-discovery").status_code == 401
    body = {"identity": "native:oil_up_3m:network:v1", "action": "promote"}
    assert client.post("/api/v1/ml/lifecycle/transition", json=body).status_code == 401


def test_reads_are_open_to_any_signed_in_member(client):
    h = headers(client, "analyst")
    registry = client.get("/api/v1/ml/lifecycle", headers=h)
    assert registry.status_code == 200
    body = registry.json()
    by_id = {r['id']: r for r in body['records']}
    # The default champion serves without a promotion, so it must not offer one it cannot honour.
    assert by_id['native:oil_up_3m:champion:untrained']['actions'] == []
    assert by_id['native:oil_up_3m:network:untrained']['actions'] == ['promote']
    assert body['identity_contract'].startswith('family:')

    discovery = client.get("/api/v1/ml/factor-discovery", headers=h)
    assert discovery.status_code == 200
    payload = discovery.json()
    assert payload['running'] is False
    assert 'No archived model inputs' not in str(payload)
    assert payload['ledger']['counts'] == {}          # a scratch ledger: no evidence yet
    assert payload['interrupted_runs'] == []


def test_a_transition_needs_pm_or_risk_and_reports_a_hold_not_a_fake_success(client):
    body = {"identity": "native:oil_up_3m:champion:v1", "action": "retire", "note": "test"}
    forbidden = client.post("/api/v1/ml/lifecycle/transition", json=body, headers=headers(client, "analyst"))
    assert forbidden.status_code == 403

    held = client.post("/api/v1/ml/lifecycle/transition", json=body, headers=headers(client, "risk"))
    assert held.status_code == 200
    result = held.json()["result"]
    # Nothing was promoted, so there is nothing to retire: the engine's own error, surfaced as a hold.
    assert result["decision"] == "hold" and "no promoted model" in result["reason"]
    assert held.json()["by"] == "risk"


def test_an_unknown_action_is_rejected_by_the_schema_not_by_the_gate(client):
    response = client.post("/api/v1/ml/lifecycle/transition",
                           json={"identity": "native:oil_up_3m:network:v1", "action": "delete"},
                           headers=headers(client, "pm"))
    assert response.status_code == 422


def test_an_unknown_artifact_family_is_a_400_not_a_500(client):
    response = client.post("/api/v1/ml/lifecycle/transition",
                           json={"identity": "bogus:thing", "action": "retire"},
                           headers=headers(client, "pm"))
    assert response.status_code == 400
    assert "Unknown artifact family" in response.json()["detail"]


def test_starting_discovery_needs_pm_or_quant_and_does_not_run_a_worker(client):
    assert client.post("/api/v1/ml/factor-discovery", headers=headers(client, "analyst")).status_code == 403
    assert client.post("/api/v1/ml/factor-discovery", headers=headers(client, "quant")).json() == {
        "queued": True, "shadow_only": False}


def test_new_platform_routes_require_sign_in_and_enforce_roles(client):
    for path in ('/api/v1/ml/candidates', '/api/v1/ml/campaigns', '/api/v1/ml/retraining', '/api/v1/ml/comparisons',
                 '/api/v1/ml/promotion-policy', '/api/v1/ml/data/periods?series=x'):
        assert client.get(path).status_code == 401, path
    h = headers(client, "analyst")
    assert client.get('/api/v1/ml/candidates', headers=h).status_code == 200
    assert client.get('/api/v1/ml/promotion-policy', headers=h).json()['version'] == 'factor-promotion-v2'
    revisions = client.get('/api/v1/ml/data/revisions?series=nope&period=2026-01', headers=h)
    assert revisions.status_code == 200 and revisions.json()['history'] == []
    assert client.post('/api/v1/ml/campaigns', json={'name': 'x campaign', 'tasks': ['oil_up_3m']}, headers=h).status_code == 403
    assert client.post('/api/v1/ml/retraining/pause', json={'reason': 'test pause'}, headers=h).status_code == 403
    assert client.post('/api/v1/ml/jobs', json={'kind': 'model_comparison', 'config': {'task': 'oil_up_3m'}}, headers=h).status_code == 403
    assert client.get('/api/v1/ml/candidates/missing123', headers=h).status_code == 404
    pm = headers(client, "pm")
    opened = client.post('/api/v1/ml/campaigns', json={'name': 'route campaign', 'tasks': ['oil_up_3m']}, headers=pm)
    assert opened.status_code == 200 and opened.json()['state'] == 'open'
    bad = client.post('/api/v1/ml/jobs', json={'kind': 'model_comparison', 'config': {'task': 'nope'}}, headers=pm)
    assert bad.status_code == 400


def test_round3_campaign_controls_enforce_roles_and_report_holds(client):
    for path in ('/api/v1/ml/maturity', '/api/v1/ml/efficiency', '/api/v1/ml/campaigns/nope'):
        assert client.get(path).status_code == 401, path
    analyst, pm = headers(client, "analyst"), headers(client, "pm")
    assert client.get('/api/v1/ml/maturity', headers=analyst).status_code == 200
    assert client.get('/api/v1/ml/efficiency', headers=analyst).json()['trials']['passed_screening'] == 0
    opened = client.post('/api/v1/ml/campaigns', json={'name': 'route round3', 'tasks': ['oil_up_3m'], 'final_months': 6}, headers=pm).json()
    cid = opened['campaign_id']
    for path, body in ((f'/api/v1/ml/campaigns/{cid}/seal', {}), (f'/api/v1/ml/campaigns/{cid}/evaluate', {'op_key': 'abc1'}),
                       (f'/api/v1/ml/campaigns/{cid}/candidates', {'candidate_id': 'abcdefgh'}), (f'/api/v1/ml/campaigns/{cid}/close', {'reason': 'nope'})):
        assert client.post(path, json=body, headers=analyst).status_code == 403, path
    held = client.post(f'/api/v1/ml/campaigns/{cid}/seal', json={}, headers=pm)
    assert held.status_code == 409 and held.json()['detail'].startswith('Held: No registered candidate')
    not_sealed = client.post(f'/api/v1/ml/campaigns/{cid}/evaluate', json={'op_key': 'abc1'}, headers=pm)
    assert not_sealed.status_code == 409 and 'only a sealed campaign' in not_sealed.json()['detail']
    stale = client.post(f'/api/v1/ml/campaigns/{cid}/close', json={'reason': 'stale view', 'expected_version': 99}, headers=pm)
    assert stale.status_code == 409 and stale.json()['detail'].startswith('Stale:')
    detail = client.get(f'/api/v1/ml/campaigns/{cid}', headers=analyst).json()
    assert detail['state'] == 'open' and 'results' not in detail and detail['policy_version'] == 'factor-promotion-v2'


def test_operations_routes_need_sign_in_and_incident_actions_need_pm_or_risk(client):
    from api.ml import operations
    for path in ('/api/v1/ml/ops/status', '/api/v1/ml/ops/schedules', '/api/v1/ml/ops/incidents', '/api/v1/ml/ops/reliability',
                 '/api/v1/ml/data/readiness', '/api/v1/ml/backups'):
        assert client.get(path).status_code == 401, path
        assert client.get(path, headers=headers(client, 'analyst')).status_code == 200, path
    keys = [i['key'] for i in operations.evaluate_incidents()]
    assert 'backup_overdue' in keys  # the scratch root has never been backed up
    url = '/api/v1/ml/ops/incidents/backup_overdue/'
    assert client.post(url + 'acknowledge', json={}).status_code == 401
    assert client.post(url + 'acknowledge', json={}, headers=headers(client, 'analyst')).status_code == 403
    assert client.post(url + 'acknowledge', json={}, headers=headers(client, 'pm')).json()['state'] == 'acknowledged'
    assert client.post(url + 'resolve', json={'note': 'drill'}, headers=headers(client, 'risk')).json()['state'] == 'resolved'
    assert client.post(url + 'resolve', json={'note': 'again'}, headers=headers(client, 'risk')).status_code == 409
    assert client.post('/api/v1/ml/ops/incidents/unknown/resolve', json={}, headers=headers(client, 'pm')).status_code == 404
    assert client.post(url + 'delete', json={}, headers=headers(client, 'pm')).status_code in (400, 404, 405, 422)


def test_polled_discovery_status_carries_only_display_columns(client):
    from api.ml import research_ledger as L
    L.append('factor_run', 'run-trim', {'run_at': '2026-11-13T00:00:00+00:00', 'results': [
        {'factor': 'f', 'task': 't', 'p_value': .5, 'adjusted_p': .9, 'status': 'rejected', 'evaluation_detail': ['x'] * 500}]})
    body = client.get('/api/v1/ml/factor-discovery', headers=headers(client, 'analyst')).json()
    for r in body.get('results', []):
        assert 'evaluation_detail' not in r
    for run in (body.get('ledger') or {}).get('recent_runs', []):
        assert 'results' not in run
