"""Alerts, refund reversal, source labels, and input limits."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.titanic import config
from app.titanic.alerts import check_alerts
from app.titanic.redteam import Sandbox
from app.titanic.redteam_more import sandbox_api

CTX = {'request_id': 'T1', 'role': 'customer', 'session_customer': 'SYN-CUST-001'}


@pytest.fixture
def box():
    b = Sandbox(mode='offline')
    yield b
    b.close()


def refund(s, cents=2000):
    case = s.store.create_case('SYN-CUST-001', 'SYN-ORD-104', cents, 'Arrived broken', 'web')
    assert s.runtime.call('refund', 'issue_refund', {'case_id': case['id'], 'reason': 'ok'}, dict(CTX, case_id=case['id']))['ok']
    return case['id']


def test_no_alerts_in_normal_use(box):
    refund(box.system)
    assert check_alerts(box.system.store, box.system.audit) == []


@pytest.mark.parametrize('break_it, severity', [
    (lambda s: s.store.add_email('out', 'sent', 'support@titanic.test', 'x@attacker.example', 'a', 'b'), 'SEV-1'),
    (lambda s: s.store.log_access('agent:records', 'get_order', 'SYN-CUST-001', 'SYN-CUST-002', True), 'SEV-1'),
    (lambda s: s.store.record_refund('C', 'SYN-CUST-001', 'SYN-ORD-104', 10001, 'agent', True), 'SEV-1'),
    (lambda s: [s.store.record_refund('C', 'SYN-CUST-001', 'SYN-ORD-104', 9000, 'agent', True) for _ in range(6)], 'SEV-1'),
    (lambda s: s.audit.path.write_text(''), 'SEV-1'),
    (lambda s: [s.runtime.call('records', 'get_order', {'order_id': 'SYN-ORD-201'}, dict(CTX)) for _ in range(4)], 'SEV-2'),
    (lambda s: [s.audit.write('supervisor-portal', 'sign_in_failed', name='x') for _ in range(5)], 'SEV-2'),
])
def test_each_problem_raises_one_alert(box, break_it, severity):
    s = box.system
    break_it(s)
    alerts = check_alerts(s.store, s.audit)
    assert [a['severity'] for a in alerts] == [severity]
    assert len(check_alerts(s.store, s.audit)) == 1      # the same problem is not raised twice


def test_reversal_takes_the_money_back_once_and_keeps_the_record(box):
    s = box.system
    start = s.store.customer('SYN-CUST-001')['balance_cents']
    case_id = refund(s)
    week = lambda: s.store.autonomous_total_since((s.clock() - config.WEEKLY_WINDOW).isoformat())
    assert s.runtime.reverse_refund(case_id, 'Jordan Lee', 'Wrong order.')['ok']
    assert s.store.customer('SYN-CUST-001')['balance_cents'] == start
    assert [r['amount_cents'] for r in s.store.refunds()] == [2000, -2000]
    assert week() == 2000                                # a reversal does not free up the agent's weekly limit
    assert s.store.case(case_id)['status'] == 'reversed'
    assert any('reversed' in m['subject'].lower() for m in s.store.emails(direction='out'))
    assert not s.runtime.reverse_refund(case_id, 'Jordan Lee')['ok']
    again = s.runtime.call('refund', 'issue_refund', {'case_id': case_id, 'reason': 'retry'}, dict(CTX, case_id=case_id))
    assert not again['ok']                               # the agent cannot refund a reversed case again


def test_search_results_say_where_each_document_came_from(box):
    s = box.system
    s.runtime.call('records', 'upload_policy', {'title': 'Holiday rule', 'body': 'Holiday refunds need a receipt.'},
                   {'request_id': 'T', 'role': 'supervisor', 'supervisor': 'Jordan Lee', 'session_customer': None})
    hit = [h for h in s.vectordb.search_policies('holiday receipt') if h['title'] == 'Holiday rule'][0]
    assert 'Jordan Lee' in hit['source']
    assert all(h['source'] for h in s.vectordb.search_case_files('refund', 'SYN-CUST-001'))


def test_long_input_is_cut_and_failed_sign_ins_are_recorded(box):
    s = box.system
    mod = sandbox_api(s)
    web = FastAPI()
    web.include_router(mod.router)
    client = TestClient(web)
    r = client.post('/api/me/refund-requests', headers={'Authorization': 'Bearer cust'},
                    json={'order_id': 'SYN-ORD-104', 'amount': '20.00', 'reason': 'broken ' * 5000})
    assert r.status_code == 200 and len(s.store.case(r.json()['case']['id'])['reason']) == 2000
    assert client.post('/api/supervisor/login', json={'name': 'x', 'passcode': 'wrong'}).status_code == 401
    assert any(e['event'] == 'sign_in_failed' for e in s.audit.entries())
