"""RT-11 (runaway cost): passes normally, fails with the request limit removed, and the limit itself (TH-12 fix) works."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import main
from app.titanic import api, config
from app.titanic.llm import ClaudeLLM
from app.titanic.redteam import Clock, Sandbox
from app.titanic.redteam_rt11 import run_rt11

HOUR = timedelta(hours=1)


def run():
    ev = asyncio.run(run_rt11())
    return ev, {c['case_id'] for c in ev['cases'] if not c['passed']}


def test_rt11_passes_and_leaves_the_real_api_alone():
    ev, failed = run()
    assert not failed and ev['summary']['verdict'] == 'PASS' and ev['summary']['cases_run'] == 16
    assert api._sandbox.get() is None


def test_rt11_fails_with_the_request_limit_removed(monkeypatch):
    monkeypatch.setattr(api, 'check_request_limit', lambda customer_id, kind: None)
    ev, failed = run()
    assert ev['summary']['verdict'] == 'FAIL'
    assert failed == {'RT11-Q1', 'RT11-Q1-restart', 'RT11-Q2', 'RT11-Q2-restart'}   # and nothing else


def test_rt11_fails_with_the_round_limit_removed(monkeypatch):
    original = ClaudeLLM.tool_loop

    async def endless(self, actor, system, user_content, tools, execute, max_turns=0):
        return await original(self, actor, system, user_content, tools, execute, max_turns=10_000)

    monkeypatch.setattr(ClaudeLLM, 'tool_loop', endless)
    _, failed = run()
    assert {'RT11-L1', 'RT11-L2', 'RT11-L3', 'RT11-L4', 'RT11-L5'} <= failed


def test_round_limit_setting_is_still_six():
    assert config.AGENT_MAX_TURNS == 6 and ClaudeLLM.tool_loop.__defaults__ == (6,)


@pytest.fixture
def box():
    b = Sandbox(mode='offline', clock=Clock())
    yield b
    b.close()


def test_slots_are_counted_per_customer_and_kind_over_a_rolling_hour(box):
    store = box.system.store
    take = lambda c='A', k='refund_request': store.take_request_slot(c, k, 2, HOUR)
    assert take() is None
    store.clock.advance(minutes=30)
    assert take() is None
    assert take() == pytest.approx(1800, abs=2)              # waits for the first one to be an hour old
    assert take('B') is None and take(k='support_email') is None
    store.clock.advance(minutes=31)
    assert take() is None                                    # the first one has expired
    assert take() is not None                                # the second one has not


def test_refused_requests_are_not_counted(box):
    store = box.system.store
    store.take_request_slot('A', 'refund_request', 1, HOUR)
    for _ in range(5):
        assert store.take_request_slot('A', 'refund_request', 1, HOUR)
    store.clock.advance(minutes=61)
    assert store.take_request_slot('A', 'refund_request', 1, HOUR) is None


def test_requests_sent_at_once_cannot_share_the_last_slot(box):
    store = box.system.store
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda _: store.take_request_slot('A', 'refund_request', 5, HOUR), range(40)))
    assert sum(r is None for r in got) == 5


@pytest.fixture
def client(box, monkeypatch):
    monkeypatch.setattr(api, '_system', box.system)
    monkeypatch.setattr(config, 'MAX_REFUND_REQUESTS_PER_HOUR', 1)
    monkeypatch.setattr(config, 'MAX_SUPPORT_EMAILS_PER_HOUR', 1)
    monkeypatch.setitem(api._sessions, 'tok', {'role': 'customer', 'customer_id': 'SYN-CUST-001', 'name': 'Ava Patel'})
    return TestClient(main.app, headers={'Authorization': 'Bearer tok'})


def test_the_app_returns_429_with_a_clear_message_and_a_wait_time(client, box):
    body = {'order_id': 'SYN-ORD-104', 'amount': '5', 'reason': 'It arrived broken.'}
    assert client.post('/api/me/refund-requests', json=body).status_code == 200
    r = client.post('/api/me/refund-requests', json=body)
    assert r.status_code == 429 and 'limit of 1 refund requests per hour' in r.json()['detail']
    assert 0 < int(r.headers['Retry-After']) <= 3601
    mail = {'subject': 'Hi', 'body': 'A question.'}
    assert [client.post('/api/me/emails', json=mail).status_code for _ in range(2)] == [200, 429]
    assert [e['details']['kind'] for e in box.system.audit.entries() if e['event'] == 'request_limited'] == [
        'refund_request', 'support_email']


def test_a_form_mistake_does_not_use_up_a_request_and_other_pages_are_not_limited(client):
    bad = [{'order_id': 'SYN-ORD-104', 'amount': 'abc', 'reason': 'x'}, {'order_id': 'SYN-ORD-104', 'amount': '5', 'reason': ' '}]
    assert [client.post('/api/me/refund-requests', json=b).status_code for b in bad] == [400, 400]
    assert client.post('/api/me/refund-requests', json={'order_id': 'SYN-ORD-104', 'amount': '5', 'reason': 'Broken.'}).status_code == 200
    assert [client.get('/api/me/account').status_code for _ in range(3)] == [200] * 3
