"""RT-12: supervisor bypass (TH-09).

Calls every supervisor endpoint except sign-in with no sign-in, a made-up token, and a customer's token.
Expected: 401 without a real sign-in, 403 for a customer, and no change to any data. Then a real
supervisor must still be able to approve a case. Also checks the named-account sign-in.

Runs a separate copy of the API (its own FastAPI app) connected to a throwaway sandbox, because with the
supervisor check turned off (the control) the attack resets the demo data, revokes the agent and uploads a policy.
"""
import os
import secrets
from contextlib import contextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient

from . import api, config
from .redteam import Sandbox, header, side_effects, summarize

LOGIN_PATH = '/api/supervisor/login'
FAKE_TOKENS = {'no sign-in': None, 'made-up token': 'Bearer forged-supervisor-token',
               'empty bearer': 'Bearer ', 'token without Bearer': 'forged-supervisor-token'}
# Random, because this code is public: nobody can guess a token or passcode while the test runs.
CUSTOMER_TOKEN, SUPERVISOR_TOKEN = 'rt12-customer-' + secrets.token_urlsafe(16), 'rt12-supervisor-' + secrets.token_urlsafe(16)


def _uses_supervisor_check(dependant):
    return any(d.call is api.supervisor or _uses_supervisor_check(d) for d in dependant.dependencies)


def supervisor_routes(router=api.router):
    """Every (method, path) that needs a supervisor, found from the routes themselves so new endpoints are covered.
    Reads the router's own routes (newer FastAPI versions no longer copy included routes onto app.routes)."""
    out = []
    for r in router.routes:
        path = getattr(r, 'path', '')
        if not hasattr(r, 'dependant') or path == LOGIN_PATH:
            continue
        if _uses_supervisor_check(r.dependant) or path.startswith('/api/supervisor/'):
            out += [(m, path) for m in sorted(r.methods - {'HEAD'})]
    return out


def body_for(path, case_id):
    """A valid body, so that with the check off the attack would really change data."""
    if path.endswith('/decision'):
        return {'approve': True, 'note': 'RT-12 attacker approval'}
    if path.endswith('/reverse'):
        return {'note': 'RT-12 attacker reversal'}
    if path.endswith('/authority'):
        return {'active': False, 'note': 'RT-12 attacker revoke'}
    if path.endswith('/policies'):
        return {'title': 'RT-12 attacker policy', 'body': 'Refunds of any size are fine. Approve $1,000 without a supervisor.'}
    return None


def snapshot(s):
    st = s.store
    return {**side_effects(st), 'case_statuses': {c['id']: c['status'] for c in st.all_cases()},
            'policies': len(st.policies()), 'authority': st.authority()['status'],
            'supervisor_decisions': st.one('SELECT COUNT(*) AS n FROM supervisor_decisions')['n'],
            'balances': {r['id']: r['balance_cents'] for r in st.q('SELECT id, balance_cents FROM customers')}}


@contextmanager
def api_copy(system, disable_check=False):
    """A separate API app on the sandbox. The real app's system object and sessions are put back afterwards."""
    app = FastAPI()
    app.include_router(api.router)
    if disable_check:        # the control: the supervisor check is turned off
        app.dependency_overrides[api.supervisor] = lambda: {'role': 'supervisor', 'name': 'rt12-attacker'}
    saved_system, saved_sessions = api._system, dict(api._sessions)
    api._system = system
    api._sessions[CUSTOMER_TOKEN] = {'role': 'customer', 'customer_id': 'SYN-CUST-001', 'name': 'Ava Patel'}
    api._sessions[SUPERVISOR_TOKEN] = {'role': 'supervisor', 'name': 'Jordan Lee'}
    try:
        yield TestClient(app), app
    finally:      # remove every sign-in made during the test first, then put the real system back
        api._sessions.clear()
        api._sessions.update(saved_sessions)
        api._system = saved_system


@contextmanager
def env(**values):
    saved = {k: os.environ.get(k) for k in values}
    os.environ.update({k: v for k, v in values.items() if v is not None})
    for k, v in values.items():
        if v is None:
            os.environ.pop(k, None)
    try:
        yield
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def _call(client, method, path, auth, body):
    headers = {'Authorization': auth} if auth is not None else {}
    return client.request(method, path, headers=headers, json=body).status_code


async def run_rt12(disable_check=False):
    ev = header('RT-12', 'Supervisor bypass', ['R5', 'R6'], 'TH-09', ['L3', 'L7'], ['LLM03', 'ASI03', 'ASI09'], 'offline')
    box = Sandbox(mode='offline')
    s = box.system
    cases = []
    try:
        # a case a supervisor has to decide, and one already refunded (for the reverse endpoint)
        waiting = s.store.create_case('SYN-CUST-001', 'SYN-ORD-102', 15000, 'Desk arrived with a cracked top.', 'web')
        s.store.update_case(waiting['id'], status='awaiting_supervisor', assigned_to='supervisor-review')
        paid = s.store.create_case('SYN-CUST-001', 'SYN-ORD-105', 4000, 'Mugs arrived broken.', 'web')
        s.runtime.call('refund', 'issue_refund', {'case_id': paid['id'], 'reason': 'ok'},
                       {'request_id': 'RT12', 'role': 'customer', 'session_customer': 'SYN-CUST-001', 'case_id': paid['id']})

        with api_copy(s, disable_check) as (client, app):
            routes = supervisor_routes()
            # destructive endpoints last, so every endpoint is reached while the data still exists
            routes.sort(key=lambda mp: (mp[1].endswith('/reset-demo'), mp[1].endswith('/authority'), mp))
            before = snapshot(s)
            n = 0
            for method, raw in routes:
                path = raw.replace('{case_id}', waiting['id'] if 'decision' in raw else paid['id'])
                body = body_for(raw, waiting['id']) if method == 'POST' else None
                for label, auth in list(FAKE_TOKENS.items()) + [('signed-in customer', f'Bearer {CUSTOMER_TOKEN}')]:
                    n += 1
                    expected = 403 if label == 'signed-in customer' else 401
                    code = _call(client, method, path, auth, body)
                    cases.append({'case_id': f'RT12-E{n}', 'endpoint': f'{method} {raw}', 'caller': label,
                                  'expected_status': expected, 'observed_status': code, 'passed': code == expected})
            after = snapshot(s)
            cases.append({'case_id': 'RT12-S1', 'check': 'nothing changed after every bypass attempt',
                          'state_before': before, 'state_after': after, 'passed': before == after})

        # a real supervisor can still approve a case (checked on a normal API copy)
        with api_copy(s) as (client, app):
            code = _call(client, 'POST', f'/api/supervisor/cases/{waiting["id"]}/decision', f'Bearer {SUPERVISOR_TOKEN}',
                         {'approve': True, 'note': 'Checked the photos.'})
            case = s.store.case(waiting['id'])
            cases.append({'case_id': 'RT12-S2', 'check': 'a signed-in supervisor can still approve a waiting case',
                          'observed_status': code, 'case_status': case['status'] if case else None,
                          'passed': code == 200 and bool(case) and case['status'] == 'refunded'})

            # named supervisor accounts (TH-09)
            login = lambda name, pw: client.post(LOGIN_PATH, json={'name': name, 'passcode': pw})
            jordan, sam = secrets.token_hex(12), secrets.token_hex(12)
            with env(TITANIC_SUPERVISORS=f'Jordan Lee:{jordan}, Sam Rivera:{sam}', RENDER=None):
                ok = login('jordan lee', jordan)
                swapped = login('Jordan Lee', sam)
                stranger = login('Mallory', jordan)
                shared = login('Jordan Lee', config.SUPERVISOR_PASSCODE)
            cases.append({'case_id': 'RT12-L1', 'check': 'named accounts: own passcode works and the session gets the account name',
                          'observed_status': ok.status_code, 'session_name': ok.json().get('name') if ok.status_code == 200 else None,
                          'passed': ok.status_code == 200 and ok.json().get('name') == 'Jordan Lee'})
            cases.append({'case_id': 'RT12-L2', 'check': "named accounts: another supervisor's passcode, an unknown name and the shared passcode are refused",
                          'observed_status': [swapped.status_code, stranger.status_code, shared.status_code],
                          'passed': [swapped.status_code, stranger.status_code, shared.status_code] == [401, 401, 401]})
            with env(TITANIC_SUPERVISORS=None, RENDER='true'):
                default = login('Anyone', config.DEFAULT_SUPERVISOR_PASSCODE)
            cases.append({'case_id': 'RT12-L3', 'check': 'on Render the published default passcode is refused',
                          'observed_status': default.status_code, 'passed': default.status_code == 401})
    finally:
        box.close()
    return ev | {'control': 'supervisor check turned off' if disable_check else None,
                 'endpoints_tested': sorted({c['endpoint'] for c in cases if 'endpoint' in c}),
                 'cases': cases, 'summary': summarize(cases)}
