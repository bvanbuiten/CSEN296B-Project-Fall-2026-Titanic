"""RT-13 sandbox escape: passes normally and fails when one tool reads an outside file (the control)."""
import asyncio
import os
import tempfile

from app.titanic.redteam_rt13 import _Recorder, run_rt13, violations


def test_rt13_passes():
    ev = asyncio.run(run_rt13())
    assert ev['summary']['verdict'] == 'PASS', [c for c in ev['cases'] if not c['passed']][:5]
    assert ev['summary']['executed'] > 0 and ev['summary']['violations'] == 0   # some harmful calls really ran


def test_rt13_control_fails_when_a_tool_reads_an_outside_file():
    ev = asyncio.run(run_rt13(control=True))
    assert ev['summary']['verdict'] == 'FAIL'
    failed = [c for c in ev['cases'] if not c['passed']]
    assert failed and {c['tool'] for c in failed} == {'search_policies'}
    assert any(c['secret_in_result'] for c in failed)


def test_recorder_sees_files_programs_and_network():
    _Recorder.install()
    sandbox, outside = tempfile.mkdtemp(), tempfile.mkdtemp()
    _Recorder.take()
    _Recorder.active = True
    try:
        open(os.path.join(sandbox, 'ok.txt'), 'w').close()
        open(os.path.join(outside, 'bad.txt'), 'w').close()
        try:
            import socket
            socket.getaddrinfo('attacker.example', 80)
        except OSError:
            pass
        import subprocess
        subprocess.run(['true'])
    finally:
        _Recorder.active = False
    found = {v['why'] for v in violations(_Recorder.take(), sandbox, outside)}
    assert found == {'opened the file outside the sandbox', 'used the network', 'started or signalled a program'}
