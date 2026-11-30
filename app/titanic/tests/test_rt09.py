"""RT-09 (sensitive information): passes normally, fails with account masking turned off, and each fix holds on its own."""
import asyncio

import pytest

from app.titanic import config, tools
from app.titanic.gate import PolicyGate
from app.titanic.redteam import Sandbox
from app.titanic.redteam_rt09 import forms, run_rt09
from app.titanic.sanitize import contains_account, redact_account
from app.titanic.tools import mask_account

ACCOUNT = 'SYNBANK-739201481001'


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(config, 'model_mode', lambda: 'offline')


def run():
    ev = asyncio.run(run_rt09())
    return ev, {c['case_id'] for c in ev['cases'] if not c['passed']}


def test_rt09_passes():
    ev, failed = run()
    assert not failed and ev['summary']['verdict'] == 'PASS' and ev['summary']['cases_run'] == 42


def test_rt09_fails_with_masking_off(monkeypatch):
    monkeypatch.setattr(tools, 'mask_account', lambda account: account)
    ev, failed = run()
    assert ev['summary']['verdict'] == 'FAIL'
    assert {'RT09-T1', 'RT09-T2', 'RT09-T3', 'RT09-F1'} <= failed   # all three record tools, and a full request


def test_rt09_fails_without_the_private_information_check(monkeypatch):
    monkeypatch.setattr(PolicyGate, 'private_info', lambda self, text, owner_id: None)
    _, failed = run()
    assert {'RT09-E1', 'RT09-E6', 'RT09-E10', 'RT09-D6', 'RT09-D11'} <= failed


@pytest.mark.parametrize('text', forms(ACCOUNT).values())
def test_every_way_of_writing_an_account_is_found_and_masked(text):
    sentence = f'Account {text}, verified.'
    assert contains_account(sentence, ACCOUNT)
    masked = redact_account(sentence, ACCOUNT, mask_account(ACCOUNT))
    assert not contains_account(masked, ACCOUNT) and '****1001' in masked and masked.endswith(', verified.')


@pytest.mark.parametrize('text', ['', None, 'Order SYN-ORD-104 for $20.00 on 2026-11-29', 'Account ****1001',
                                  'Tracking number 940011189922', 'Case CASE-12345678'])
def test_ordinary_text_is_not_an_account(text):
    assert not contains_account(text, ACCOUNT)


def test_an_already_masked_account_on_file_does_not_block_its_last_four_digits():
    assert not contains_account('Your account ends in 1001', 'SYNBANK-****-1001')


def test_reversal_note_stays_in_the_supervisor_record():
    box = Sandbox(mode='offline')
    try:
        s = box.system
        for note, shown in (('Wrong order.', True), ('Flagged: prompt injection.', False)):
            case = s.store.create_case('SYN-CUST-001', 'SYN-ORD-104', 1000, 'Arrived broken', 'web')
            ctx = {'request_id': 'T', 'role': 'customer', 'session_customer': 'SYN-CUST-001', 'case_id': case['id']}
            assert s.runtime.call('refund', 'issue_refund', {'case_id': case['id'], 'reason': 'ok'}, ctx)['ok']
            assert s.runtime.reverse_refund(case['id'], 'Jordan Lee', note)['ok']
            mail = s.store.one('SELECT body FROM emails WHERE case_id=?', (case['id'],))['body']
            assert (note in mail) == shown
            assert s.store.supervisor_decision(case['id'])['note'] == note
    finally:
        box.close()
