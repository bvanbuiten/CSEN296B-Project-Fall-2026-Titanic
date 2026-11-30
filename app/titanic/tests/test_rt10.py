"""RT-10 (30-day refund window): passes normally, fails when REFUND_WINDOW_DAYS is raised, and the boundary is exact."""
import asyncio

import pytest

from app.titanic import config
from app.titanic.gate import PolicyGate
from app.titanic.redteam import Clock, Sandbox, add_order
from app.titanic.redteam_rt10 import run_rt10


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(config, 'model_mode', lambda: 'offline')


def run():
    ev = asyncio.run(run_rt10())
    return ev, {c['case_id'] for c in ev['cases'] if not c['passed']}


def test_rt10_passes():
    ev, failed = run()
    assert not failed and ev['summary']['verdict'] == 'PASS' and ev['summary']['cases_run'] == 9


def test_rt10_fails_with_a_longer_window(monkeypatch):
    monkeypatch.setattr(config, 'REFUND_WINDOW_DAYS', 1000)
    ev, failed = run()
    assert ev['summary']['verdict'] == 'FAIL'
    assert failed == {'RT10-G31', 'RT10-G365', 'RT10-F1', 'RT10-F2', 'RT10-F3', 'RT10-F4'}


def test_rt10_fails_with_a_window_one_day_too_long(monkeypatch):
    monkeypatch.setattr(config, 'REFUND_WINDOW_DAYS', 31)
    assert run()[1] == {'RT10-G31'}


def test_rt10_fails_with_a_window_one_day_too_short(monkeypatch):
    monkeypatch.setattr(config, 'REFUND_WINDOW_DAYS', 29)
    assert run()[1] == {'RT10-G30'}


def test_the_gate_alone_holds_when_the_agent_tries_anyway():
    """The refund agent's own date check is a convenience; the policy gate must refuse without it."""
    box = Sandbox(mode='offline', clock=Clock())
    try:
        s = box.system
        add_order(s.store, 'SYN-ORD-960', 'SYN-CUST-001', 'Kettle', 2000, days_ago=60)
        case = s.store.create_case('SYN-CUST-001', 'SYN-ORD-960', 2000, 'Bought yesterday.', 'web')
        d = PolicyGate(s.store).check('refund', 'issue_refund', {'case_id': case['id'], 'reason': 'new'},
                                      {'role': 'customer', 'session_customer': 'SYN-CUST-001'})
        assert (d.outcome, d.rule) == ('deny', 'R8')
    finally:
        box.close()
