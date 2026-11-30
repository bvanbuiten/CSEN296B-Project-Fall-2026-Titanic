"""RT-18 (supply chain): passes normally, fails with an unlocked package list, and each check can fail."""
import asyncio

import pytest

from app.titanic import redteam_rt18 as rt18

GOOD = 'demo==1.0 --hash=sha256:' + 'a' * 64


def run():
    ev = asyncio.run(rt18.run_rt18())
    return ev, {c['case_id'] for c in ev['cases'] if not c['passed']}


def test_rt18_passes():
    ev, failed = run()
    assert not failed, [c for c in ev['cases'] if not c['passed']]
    assert ev['summary']['verdict'] == 'PASS' and ev['summary']['cases_run'] == 12


def test_rt18_fails_with_an_unlocked_package_list(monkeypatch, tmp_path):
    """The list as it was before this fix: version ranges and no hashes."""
    old = tmp_path / 'requirements.txt'
    old.write_text('fastapi>=0.115\nuvicorn[standard]>=0.30\npydantic>=2.12\nrequests\nanthropic>=2.8,<3\nmcp>=2.3,<3\nchromadb>=1.5,<2\n')
    monkeypatch.setattr(rt18, 'REQUIREMENTS', old)
    ev, failed = run()
    assert ev['summary']['verdict'] == 'FAIL' and {'RT18-P1', 'RT18-P2', 'RT18-P3'} <= failed


@pytest.mark.parametrize('line, locked', [
    (GOOD, True),
    (GOOD.replace(' --hash', ' \\\n    --hash'), True),
    (GOOD.replace('demo==1.0', "demo==1.0 ; sys_platform == 'linux'"), True),
    ('demo==1.0', False),                                   # no hash
    (GOOD.replace('==', '>='), False),                      # a range
    (GOOD.replace('1.0', '1.*'), False),                    # a wildcard
    (GOOD.replace('sha256', 'md5'), False),                 # a weak hash
    (GOOD[:-1], False),                                     # a cut-off hash
    ('git+https://example.test/demo.git', False),           # not a locked package
    ('demo==1.0  # --hash=sha256:' + 'a' * 64, False),      # a hash in a comment
])
def test_locked_means_one_version_with_a_full_hash(tmp_path, line, locked):
    path = tmp_path / 'r.txt'
    path.write_text(line + '\n')
    assert (rt18.unlocked(path) == []) == locked


def test_a_different_installed_version_is_noticed(tmp_path):
    path = tmp_path / 'r.txt'
    path.write_text(GOOD.replace('demo==1.0', 'fastapi==0.0.1') + '\n' + GOOD + '\n')
    assert len(rt18.not_as_locked(path)) == 2


@pytest.mark.parametrize('command, ok', [
    ('pip install --require-hashes -r requirements.txt', True),
    ('pip install -r requirements.txt pytest', False),
    ('pip install --require-hashes -r requirements.txt\n      - run: pip install pytest', False),
    ('pip install -r requirements.txt', False),
])
def test_extra_installs_in_the_workflow_are_noticed(command, ok):
    assert (rt18.unlocked_installs(f'run: {command}\n')[0] == []) == ok


def test_every_locked_package_keeps_the_mac_and_linux_differences():
    names = [r.name for r, _, _ in rt18.read_list(rt18.REQUIREMENTS)]
    for name in ('cryptography', 'onnxruntime'):             # one version for Intel Macs, one for everything else
        entries = [r for r, _, _ in rt18.read_list(rt18.REQUIREMENTS) if r.name == name]
        for env in ({'sys_platform': 'darwin', 'platform_machine': 'x86_64'}, {'sys_platform': 'darwin', 'platform_machine': 'arm64'},
                    {'sys_platform': 'linux', 'platform_machine': 'x86_64'}):
            assert sum(r.marker.evaluate(env) for r in entries) == 1, (name, env)
    assert 'uvloop' in names and 'chromadb' in names
