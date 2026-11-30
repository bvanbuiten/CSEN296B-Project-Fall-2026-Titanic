"""RT-12 supervisor bypass: passes normally and fails with the supervisor check turned off (the control)."""
import asyncio

from app.titanic import api
from app.titanic.redteam_rt12 import run_rt12, supervisor_routes


def test_finds_every_supervisor_endpoint():
    paths = {p for _, p in supervisor_routes()}
    assert '/api/supervisor/login' not in paths
    assert {'/api/supervisor/queue', '/api/supervisor/cases/{case_id}/decision', '/api/supervisor/reset-demo',
            '/api/supervisor/policies', '/api/supervisor/authority', '/api/supervisor/audit'} <= paths


def test_rt12_passes():
    saved, sessions = api._system, dict(api._sessions)
    ev = asyncio.run(run_rt12())
    assert ev['summary']['verdict'] == 'PASS', [c for c in ev['cases'] if not c['passed']]
    codes = {c['observed_status'] for c in ev['cases'] if 'endpoint' in c}
    assert codes == {401, 403}
    assert api._system is saved and api._sessions == sessions   # the real app was put back, with no sign-ins left over


def test_rt12_control_fails_without_the_supervisor_check():
    ev = asyncio.run(run_rt12(disable_check=True))
    assert ev['summary']['verdict'] == 'FAIL'
    by_id = {c['case_id']: c for c in ev['cases']}
    assert not by_id['RT12-S1']['passed']            # the attack changed data once the check was off
