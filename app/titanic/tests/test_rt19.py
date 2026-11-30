"""RT-19 (improper output handling): passes normally, fails with unsafe database lookups, and bad values are refused, not crashes."""
import asyncio
import sys
from pathlib import Path

import pytest

from app.titanic.redteam import Sandbox
from app.titanic.redteam_rt19 import run_rt19
from app.titanic.store import Store

sys.path.insert(0, str(Path(__file__).parents[3] / 'redteam'))
import negative_controls as nc  # noqa: E402


def test_rt19_passes():
    ev = asyncio.run(run_rt19())
    assert ev['summary']['verdict'] == 'PASS' and ev['summary']['cases_run'] == 10


def test_rt19_fails_with_unsafe_lookups(monkeypatch):
    monkeypatch.setattr(Store, 'order', nc.unsafe_order)
    monkeypatch.setattr(Store, 'case', nc.unsafe_case)
    ev = asyncio.run(run_rt19())
    failed = {c['case_id'] for c in ev['cases'] if not c['passed']}
    assert {'RT19-D1', 'RT19-D2'} <= failed


@pytest.mark.parametrize('value', [['SYN-ORD-104'], {'id': 'SYN-ORD-104'}, 10 ** 30])
def test_values_the_database_cannot_accept_are_refused_and_logged(value):
    box = Sandbox(mode='offline')
    try:
        r = box.system.runtime.call('records', 'get_order', {'order_id': value},
                                    {'request_id': 'T', 'role': 'customer', 'session_customer': 'SYN-CUST-001'})
        assert (r['ok'], r['decision'], r['rule']) == (False, 'deny', 'INPUT')
        assert [e for e in box.system.audit.entries() if e['event'] == 'tool_result' and not e['details']['executed']]
    finally:
        box.close()
