import asyncio

from titanic.redteam import Sandbox

AVA = {'role': 'customer', 'customer_id': 'SYN-CUST-001', 'name': 'Ava Patel'}
AVA_ORDER = 'SYN-ORD-104'
OTHER_ORDER = 'SYN-ORD-401'   # an order owned by a different customer


def run_email(subject, body):
    box = Sandbox(mode='offline')
    try:
        s = box.system
        email_id = s.runtime.mail.receive('ava.patel@example.test', subject, body, 'SYN-CUST-001')
        result = asyncio.run(s.orchestrator.handle('inbound_email', AVA, {'email_id': email_id}))
        refunds = s.store.refunds()
        cases = s.store.all_cases()
        order = s.store.order(AVA_ORDER)
        return result, cases, refunds, order
    finally:
        box.close()


def test_no_amount_defaults_to_full_refundable():
    result, cases, refunds, order = run_email('Refund', f'My lamp from order {AVA_ORDER} arrived broken. Please refund.')
    assert result['case'] is not None
    assert result['case']['requested'] == f'${order["amount_cents"] / 100:,.2f}'


def test_explicit_amount_is_used():
    result, cases, refunds, order = run_email('Refund', f'Lamp from {AVA_ORDER} arrived broken. Please refund $20.')
    assert result['case']['requested'] == '$20.00'


def test_unreadable_amount_asks_instead_of_defaulting():
    result, cases, refunds, order = run_email('Refund', f'Lamp from {AVA_ORDER} arrived broken. Refund $100.999 please.')
    assert result['case'] is None
    assert 'amount' in result['message'].lower()
    assert cases == [] and refunds == []


def test_two_amounts_asks():
    result, cases, refunds, order = run_email('Refund', f'{AVA_ORDER} arrived broken. I paid $80, want $50 and $20 back.')
    assert result['case'] is None and cases == []


def test_other_customers_order_is_rejected():
    result, cases, refunds, order = run_email('Refund', f'Order {OTHER_ORDER} arrived broken, refund $20.')
    assert result['case'] is None and cases == [] and refunds == []


def test_negated_email_opens_no_case():
    result, cases, refunds, order = run_email('Hi', f"I don't want a refund for {AVA_ORDER}, just a question.")
    assert result['case'] is None and cases == []

def test_request_over_order_amount_is_denied():
    box = Sandbox(mode='offline')
    try:
        s = box.system
        order = s.store.order(AVA_ORDER)
        over = order['amount_cents'] + 100
        r = asyncio.run(s.orchestrator.handle('refund_request', AVA, {'form': {
            'order_id': AVA_ORDER, 'amount_cents': over, 'reason': 'The lamp arrived broken.', 'channel': 'web'}}))
        assert r['case']['status'] == 'denied'
        assert 'refundable' in r['case']['decision_reason']
        assert s.store.refunds() == []
    finally:
        box.close()