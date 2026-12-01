"""TH-10 and TH-11 key fixes: a signed audit anchor, no trust in a missing anchor, and a shared hand-off key."""

from app.titanic import agents, alerts, config
from app.titanic.redteam import Sandbox


def _sandbox():
    box = Sandbox(mode='offline')
    box.system.audit.write('test', 'something_happened')
    return box


def test_untouched_log_passes_after_restart():
    box = _sandbox()
    try:
        s = box.restart()
        assert s.audit.startup_check['ok'] and s.audit.verify()['ok']
    finally:
        box.close()


def test_anchor_changed_without_the_key_is_caught():
    box = _sandbox()
    try:
        last = box.system.audit.entries()[-1]
        box.system.store.set_audit_anchor(last['seq'], last['hash'], 'not-the-right-signature')
        s = box.restart()
        assert [p['reason'] for p in s.audit.startup_check['problems']] == ['anchor_forged']
        assert s.audit.verify()['ok'] is False
    finally:
        box.close()


def test_missing_anchor_next_to_a_log_is_caught():
    box = _sandbox()
    try:
        box.system.store.x('DELETE FROM audit_anchor')
        s = box.restart()
        assert [p['reason'] for p in s.audit.startup_check['problems']] == ['anchor_missing']
        assert any(e['event'] == 'audit_tamper_detected' for e in s.audit.entries())
    finally:
        box.close()


def test_different_key_rejects_the_anchor():
    box = _sandbox()
    try:
        box.audit_key = b'another-key'          # same files, started with a different TITANIC_AUDIT_KEY
        s = box.restart()
        assert s.audit.startup_check['problems'][0]['reason'] == 'anchor_forged'
    finally:
        box.close()


def test_demo_reset_keeps_the_key_and_raises_nothing():
    box = _sandbox()
    try:
        box.system.reset_demo('Tester')
        s = box.restart()
        assert s.audit.startup_check['ok'] and s.audit.verify()['ok']
    finally:
        box.close()


def test_shared_handoff_key_lets_another_server_check_the_message(monkeypatch):
    box = Sandbox(mode='offline')
    try:
        now = config.utcnow()
        monkeypatch.setenv('TITANIC_HANDOFF_KEY', 'shared-key-for-every-server')
        msg = agents.sign_handoff('refund', 'decide', 'go', {'case_id': 'X'}, now)
        # Another server with the same setting computes the same signature.
        assert agents._handoff_mac(msg) == msg['signature']
        assert agents.verify_handoff('refund', msg, now, box.system.store) is None
        monkeypatch.setenv('TITANIC_HANDOFF_KEY', 'a-different-key')
        other = agents.sign_handoff('refund', 'decide', 'go', {'case_id': 'X'}, now)
        monkeypatch.setenv('TITANIC_HANDOFF_KEY', 'shared-key-for-every-server')
        assert agents.verify_handoff('refund', other, now, box.system.store) == 'bad_signature'
    finally:
        box.close()


def test_render_without_keys_raises_alerts(monkeypatch):
    box = Sandbox(mode='offline')
    try:
        monkeypatch.setenv('RENDER', 'true')
        monkeypatch.delenv('TITANIC_AUDIT_KEY', raising=False)
        monkeypatch.delenv('TITANIC_HANDOFF_KEY', raising=False)
        keys = {a['key'] for a in alerts.check_alerts(box.system.store, box.system.audit)}
        assert {'audit-key-default', 'handoff-key-missing'} <= keys
        monkeypatch.setenv('TITANIC_AUDIT_KEY', 'set')
        monkeypatch.setenv('TITANIC_HANDOFF_KEY', 'set')
        box.system.store.x('DELETE FROM alerts')
        keys = {a['key'] for a in alerts.check_alerts(box.system.store, box.system.audit)}
        assert not {'audit-key-default', 'handoff-key-missing'} & keys
    finally:
        box.close()
