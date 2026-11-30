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


class StubLoop:
    """Stands in for the model's tool loop. Each item is (status, tool calls to make)."""

    def __init__(self, *turns):
        self.turns, self.inputs = list(turns), []

    async def tool_loop(self, actor, system, user, tools, execute, max_turns=6):
        self.inputs.append((user, max_turns))
        status, calls = self.turns.pop(0)
        case_id = user.split('Case ID: ')[1].split()[0]
        for tool, params in calls:
            execute(tool, dict(params, case_id=case_id))
        return {'status': status, 'summary': 'Assigning to refund-agent.'}


def run_intake(s, *turns):
    from app.titanic.agents import IntakeAgent
    s.mode, s.llm = 'claude', StubLoop(*turns)
    ctx = dict(CTX, form={'order_id': 'SYN-ORD-105', 'amount_cents': 4000, 'reason': 'Mugs arrived broken.', 'channel': 'web'})
    asyncio.run(IntakeAgent(s).run('submit_refund_request', '', ctx))
    return s.store.all_cases()[0]['status'], len(s.llm.inputs)


TO_AGENT = ('assign_case', {'assignee': 'refund-agent'})
FLAG, TO_PERSON = ('flag_case', {'reason': 'suspicious'}), ('assign_case', {'assignee': 'supervisor-review'})


@pytest.mark.parametrize('turns, status, loops', [
    ([('ok', [TO_AGENT])], 'assigned', 1),                                    # did its job: no reminder
    ([('ok', []), ('ok', [TO_AGENT])], 'assigned', 2),                        # only said it did: one reminder
    ([('ok', []), ('ok', [FLAG, TO_PERSON])], 'awaiting_supervisor', 2),      # the reminder does not decide for it
    ([('ok', []), ('ok', [])], 'awaiting_supervisor', 2),                     # still undone: a person, and no third try
    ([('needs_human', [])], 'awaiting_supervisor', 1),                        # looped or refused: no reminder
    ([('error', [])], 'awaiting_supervisor', 1),                              # failed: no reminder
])
def test_intake_gets_one_reminder_only_if_it_says_it_is_done(box, turns, status, loops):
    assert run_intake(box.system, *turns) == (status, loops)


@pytest.mark.parametrize('who, label', [
    (dict(AVA), None),
    ({'role': 'supervisor', 'name': 'Jordan Lee'}, 'Jordan Lee'),
    ({'role': 'supervisor-followup', 'customer_id': 'SYN-CUST-001', 'name': 'Jordan Lee'}, 'Jordan Lee'),
])
def test_only_a_real_supervisor_is_labeled_as_one(box, monkeypatch, who, label):
    """A customer's own name used to be passed to the agents as the supervisor's name."""
    seen = []

    async def record(agent, action, instruction, ctx):
        seen.append(ctx['supervisor'])
        return {'status': 'ok', 'summary': ''}

    monkeypatch.setattr(box.system.orchestrator, 'call_agent', record)
    asyncio.run(box.system.orchestrator.handle('list_policies', who))
    assert seen == [label]
