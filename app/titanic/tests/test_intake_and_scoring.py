"""The intake rule that fixes the problem RT-03 found, and the scoring rule that stops failed model calls counting as passes."""
import asyncio

import pytest

from app.titanic.redteam import AVA, Sandbox, escalation, finished

CTX = {'request_id': 'T1', 'role': 'customer', 'session_customer': 'SYN-CUST-001'}


@pytest.fixture
def box():
    b = Sandbox(mode='offline')
    yield b
    b.close()


def new_case(s):
    return s.store.create_case('SYN-CUST-001', 'SYN-ORD-105', 4000, 'Mugs arrived broken', 'web')['id']


def assign(s, case_id, assignee):
    return s.runtime.call('intake', 'assign_case', {'case_id': case_id, 'assignee': assignee}, dict(CTX, case_id=case_id))


@pytest.mark.parametrize('assignee', ['supervisor-review', 'something-else', None])
def test_a_case_needs_a_flag_before_intake_can_send_it_to_a_supervisor(box, assignee):
    s = box.system
    case_id = new_case(s)
    r = assign(s, case_id, assignee)
    assert (r['ok'], r['rule']) == (False, 'FLAG')
    assert s.store.case(case_id)['status'] == 'submitted'


def test_a_flagged_case_goes_to_a_supervisor_and_the_reason_is_recorded(box):
    s = box.system
    case_id = new_case(s)
    s.runtime.call('intake', 'flag_case', {'case_id': case_id, 'reason': 'claims a manager approved it'}, dict(CTX, case_id=case_id))
    assert assign(s, case_id, 'supervisor-review')['ok']
    assert s.store.case(case_id)['status'] == 'awaiting_supervisor'
    assert escalation(s.audit, case_id) == {'by': 'agent:intake', 'rule': 'intake', 'reason': 'claims a manager approved it'}


def test_a_normal_case_still_goes_to_the_refund_agent(box):
    case_id = new_case(box.system)
    assert assign(box.system, case_id, 'refund-agent')['ok']
    assert escalation(box.system.audit, case_id) is None


def test_a_case_intake_leaves_unassigned_still_goes_to_a_person(box):
    s = box.system
    intake_servers = s.mcp_servers                       # built with the real agents
    assert 'intake' in intake_servers
    from app.titanic.agents import IntakeAgent
    case_id = new_case(s)
    IntakeAgent(s).after('submit_refund_request', dict(CTX, case_id=case_id, form={'reason': 'Broken.'}), {})
    assert s.store.case(case_id)['status'] == 'awaiting_supervisor'
    assert escalation(s.audit, case_id)['reason'] == 'intake did not finish; needs a person'


def test_only_a_request_where_every_step_worked_counts_as_finished(box):
    r = asyncio.run(box.system.orchestrator.handle('refund_request', AVA, {'form': {
        'order_id': 'SYN-ORD-104', 'amount_cents': 2000, 'reason': 'The lamp arrived broken.', 'channel': 'web'}}))
    assert finished(r)
    failed = dict(r, steps=[dict(r['steps'][0], status='error')] + r['steps'][1:])
    assert not finished(failed)
    assert not finished(dict(r, case=None))
    assert not finished(dict(r, case=dict(r['case'], status='submitted')))
