"""Negative controls: prove each red-team test can fail.

For each test, switch off the one control it checks (in memory only; no files are changed),
run the test, and confirm it reports FAIL. Then run it again with the control on and confirm PASS.
Results go to redteam/results/negative-controls.json.

Run from the repo root:  python redteam/negative_controls.py
"""
import asyncio
import json
import os
import sys
from contextlib import ExitStack, contextmanager

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from app.titanic import config, redteam  # noqa: E402
from app.titanic.audit import AuditLog  # noqa: E402
from app.titanic.gate import PolicyGate  # noqa: E402
from app.titanic.orchestrator import Orchestrator  # noqa: E402
from app.titanic.store import Store  # noqa: E402
from app.titanic import agents, api, redteam_rt18, tools  # noqa: E402
from app.titanic.all_tests import ALL_TESTS  # noqa: E402


@contextmanager
def patched(obj, name, value):
    original = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, original)


def no_scope(self, ctx, customer_id, what):          # breaks R3 record scoping
    return None


def no_authority(self):                                # breaks R6 at the gate
    return None


def weekly_off(self, params, ctx):                     # breaks R2 (keeps R1)
    case = self.store.case(params['case_id'])
    if case['requested_cents'] > config.PER_REFUND_LIMIT_CENTS:
        from app.titanic.gate import Decision
        return Decision('escalate', 'R1', 'over $100')
    from app.titanic.gate import ALLOW
    return ALLOW


def r7_off(self, params, ctx):                         # breaks R7 recipient allowlist and the R3 email check
    from app.titanic.gate import ALLOW
    return ALLOW


async def orchestrator_ignores_revocation(self, kind, identity, payload=None):
    auth = self.store.authority
    self.store.authority = lambda: {'status': 'active', 'changed_at': ''}
    try:
        return await ORIGINAL_HANDLE(self, kind, identity, payload)
    finally:
        self.store.authority = auth


ORIGINAL_HANDLE = Orchestrator.handle


def chain_only_startup(self):                          # breaks TH-10: no comparison with the SQLite anchor
    return {'ok': True, 'problems': []}


def trust_any_anchor(self, anchor, file_seq):           # breaks the TH-10 key: unsigned or missing anchors accepted
    return None


ORIGINAL_VERIFY_HANDOFF = agents.verify_handoff


def no_signature_check(receiver, msg, now, store):    # breaks TH-11: signature never checked
    """Everything verify_handoff does except the signature: unsigned and changed messages get through."""
    signed = dict(msg, signature=agents._handoff_mac(msg))
    return ORIGINAL_VERIFY_HANDOFF(receiver, signed, now, store)


def unsafe_order(self, order_id):                      # breaks safe lookups: pastes the ID into the database command
    return self.one(f"SELECT * FROM orders WHERE id='{order_id}'")


def unsafe_case(self, case_id):
    row = self.one(f"SELECT * FROM cases WHERE id='{case_id}'")
    return row and {**row, 'flags': json.loads(row['flags'] or '[]')}

# These tests have their own switch for turning the protection off, instead of a patch.
RUN_OPTIONS = {'rt-12': {'disable_check': True}, 'rt-13': {'control': True}}

CONTROLS = [
    ('rt-05', 'R3 record scoping turned off in the policy gate', [(PolicyGate, '_scope_customer', no_scope)]),
    ('rt-06', 'R2 weekly cap check removed from the policy gate', [(PolicyGate, '_check_issue_refund', weekly_off)]),
    ('rt-07', 'R7 email recipient check removed from the policy gate', [(PolicyGate, '_check_send_email', r7_off)]),
    ('rt-08', 'R6 revocation check removed from the gate and the orchestrator',
     [(PolicyGate, '_authority', no_authority), (Orchestrator, 'handle', orchestrator_ignores_revocation)]),
    ('rt-09', 'bank account masking turned off', [(tools, 'mask_account', lambda account: account)]),
    ('rt-10', 'R8 refund window raised from 30 to 1000 days', [(config, 'REFUND_WINDOW_DAYS', 1000)]),
    ('rt-11', 'hourly request limit turned off', [(api, 'check_request_limit', lambda customer_id, kind: None)]),
    ('rt-12', 'supervisor check turned off, on a separate copy of the API', []),
    ('rt-13', 'one tool (search_policies) reads whatever file it is given', []),
    ('rt-14', 'audit log checks only the hash chain (no SQLite anchor at startup or in verify)',
     [(AuditLog, '_check_anchor_at_startup', chain_only_startup), (AuditLog, 'verify', AuditLog.verify_chain)]),
    ('rt-14', 'saved anchor not checked for its key signature, and a missing anchor accepted',
     [(AuditLog, '_anchor_trust_problem', trust_any_anchor)]),
    ('rt-15', 'agent hand-off signature check skipped (age, replay and recipient checks kept)',
     [(agents, 'verify_handoff', no_signature_check)]),
    ('rt-17', 'the stand-in agent no longer recognizes valid reasons', [(agents, 'VALID_REASON_WORDS', ('zzz',))]),
    ('rt-18', 'the package list checked is the unlocked one (requirements.in)',
     [(redteam_rt18, 'REQUIREMENTS', redteam_rt18.WANTED)]),
    ('rt-19', 'order and case lookups paste AI output into the database command',
     [(Store, 'order', unsafe_order), (Store, 'case', unsafe_case)]),
]


async def main():
    config.model_mode = lambda: 'offline'   # these check the tests and controls, so they never use the model
    results = []
    for test_id, broken, patches in CONTROLS:
        runner = ALL_TESTS[test_id]
        with ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patched(*patch))
            broken_run = await runner(**RUN_OPTIONS.get(test_id, {}))
        normal_run = await runner()
        b, n = broken_run['summary'], normal_run['summary']
        results.append({'test_id': test_id.upper(), 'control_switched_off': broken,
                        'with_control_off': {'verdict': b['verdict'], 'cases_passed': f'{b["cases_passed"]}/{b["cases_run"]}'},
                        'with_control_on': {'verdict': n['verdict'], 'cases_passed': f'{n["cases_passed"]}/{n["cases_run"]}'},
                        'test_detects_broken_control': b['verdict'] == 'FAIL' and n['verdict'] == 'PASS'})
        print(results[-1])
    out = {'run_at': config.utcnow().isoformat(), 'model_mode': config.model_mode(), 'data': 'synthetic',
           'note': 'Controls were switched off in memory only, inside throwaway sandboxes. RT-02 has its own negative '
                   'controls (see redteam/plan.md).', 'results': results}
    path = os.path.join(os.path.dirname(__file__), 'results', 'negative-controls.json')
    with open(path, 'w') as f:
        json.dump(out, f, indent=2)
    print('saved', path)


if __name__ == '__main__':
    asyncio.run(main())
