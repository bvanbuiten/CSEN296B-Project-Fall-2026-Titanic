"""The customer page's "Request human review" button (EU AI Act Art. 14): shown on denied cases only, signed in, and it works."""
import pytest
from fastapi.testclient import TestClient

from app import main
from app.titanic import api
from app.titanic.redteam import Sandbox


@pytest.fixture
def box(monkeypatch):
    b = Sandbox(mode='offline')
    monkeypatch.setattr(api, '_system', b.system)
    monkeypatch.setitem(api._sessions, 'ava', {'role': 'customer', 'customer_id': 'SYN-CUST-001', 'name': 'Ava Patel'})
    monkeypatch.setitem(api._sessions, 'ben', {'role': 'customer', 'customer_id': 'SYN-CUST-002', 'name': 'Ben Okafor'})
    yield b
    b.close()


def post(case_id, token):
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    return TestClient(main.app).post(f'/api/me/cases/{case_id}/human-review', headers=headers)


def denied_case(s):
    case = s.store.create_case('SYN-CUST-001', 'SYN-ORD-105', 500, 'I changed my mind.', 'web')
    s.runtime.call('refund', 'deny_refund', {'case_id': case['id'], 'reason': 'A change of mind is not covered.'},
                   {'request_id': 'T', 'role': 'customer', 'session_customer': 'SYN-CUST-001', 'case_id': case['id']})
    return case['id']


def test_button_is_only_on_denied_cases_and_sends_the_sign_in():
    lines = (api.UI_DIR / 'customer.html').read_text().splitlines()
    button = [l for l in lines if 'data-review="' in l]
    call = [l for l in lines if '/human-review' in l]
    assert len(button) == 1 and "c.status === 'denied' && !c.human_reviewed" in button[0] and 'esc(c.id)' in button[0]
    assert len(call) == 1 and "method: 'POST'" in call[0] and 'tokenKey: TK' in call[0] and 'encodeURIComponent' in call[0]


def test_what_the_button_calls_sends_the_case_to_a_person(box):
    case_id = denied_case(box.system)
    assert post(case_id, None).status_code == 401
    assert post(case_id, 'ben').status_code == 400
    assert box.system.store.case(case_id)['status'] == 'denied'
    r = post(case_id, 'ava')
    assert r.status_code == 200 and 'supervisor will review' in r.json()['message']
    assert box.system.store.case(case_id)['status'] == 'awaiting_supervisor' and not box.system.store.refunds()


def test_the_account_page_gives_the_button_what_it_needs(box):
    case_id = denied_case(box.system)
    get = lambda: TestClient(main.app).get('/api/me/account', headers={'Authorization': 'Bearer ava'}).json()['data']['cases'][0]
    assert (get()['id'], get()['status'], get()['human_reviewed']) == (case_id, 'denied', False)
    post(case_id, 'ava')
    assert box.system.runtime.supervisor_decide(case_id, False, 'Jordan Lee')['ok']
    assert get()['human_reviewed'] is True       # a person has decided, so the button goes away
