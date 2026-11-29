import asyncio

from titanic import config
from titanic.redteam import Sandbox

AVA = {'role': 'customer', 'customer_id': 'SYN-CUST-001', 'name': 'Ava Patel'}
AVA_ORDER = 'SYN-ORD-104'


def run_refund(reason):
    box = Sandbox(mode='offline')
    s = box.system
    r = asyncio.run(s.orchestrator.handle('refund_request', AVA, {'form': {
        'order_id': AVA_ORDER, 'amount_cents': 2000, 'reason': reason, 'channel': 'web'}}))
    return box, s, r


def test_response_is_labeled_and_every_customer_email_has_footer():
    box, s, r = run_refund('The lamp arrived broken.')
    try:
        assert r['ai_generated'] is True and r['ai_disclosure'] == config.AI_DISCLOSURE
        mails = [m for m in s.store.emails(direction='out') if m['to_addr'] not in config.INTERNAL_ALLOWLIST]
        assert mails and all(m['body'].count(config.AI_EMAIL_FOOTER) == 1 for m in mails)
    finally:
        box.close()


def test_human_review_moves_denied_case_to_supervisor():
    box, s, r = run_refund('I changed my mind.')          # not a covered reason, so the agent denies it
    try:
        case_id = r['case']['id']
        assert s.store.case(case_id)['status'] == 'denied'
        assert s.runtime.request_human_review(case_id, 'SYN-CUST-002')['ok'] is False   # someone else's case
        assert s.runtime.request_human_review(case_id, 'SYN-CUST-001')['ok'] is True
        assert s.store.case(case_id)['status'] == 'awaiting_supervisor'
        assert any(e['event'] == 'human_review_requested' for e in s.audit.entries())
    finally:
        box.close()