"""Named supervisor accounts (TH-09): own name and passcode, the shared passcode until accounts exist,
and the published default passcode refused on Render."""
import pytest
from fastapi import HTTPException

from app.titanic import api, config
from app.titanic.redteam import Sandbox

ACCOUNTS = 'Jordan Lee:jordan-pass-1, Sam Rivera:sam:pass:2'


@pytest.fixture
def box(monkeypatch):
    b = Sandbox(mode='offline')
    monkeypatch.setattr(api, '_system', b.system)
    monkeypatch.delenv('TITANIC_SUPERVISORS', raising=False)
    monkeypatch.delenv('RENDER', raising=False)
    yield b
    b.close()


def login(name, passcode):
    return api.supervisor_login(api.SupervisorLogin(name=name, passcode=passcode))


def test_setting_is_parsed(monkeypatch):
    monkeypatch.setenv('TITANIC_SUPERVISORS', ACCOUNTS + ',  ,broken-entry, :nopass')
    assert config.supervisor_accounts() == {'Jordan Lee': 'jordan-pass-1', 'Sam Rivera:sam:pass': '2'}


def test_passcode_is_after_the_last_colon(monkeypatch):
    monkeypatch.setenv('TITANIC_SUPERVISORS', 'Jordan Lee:jordan-pass-1\nSam Rivera:sam-pass')
    assert config.supervisor_accounts() == {'Jordan Lee': 'jordan-pass-1', 'Sam Rivera': 'sam-pass'}


def test_shared_passcode_still_works_until_accounts_are_set(box):
    assert login('Kara', config.SUPERVISOR_PASSCODE)['name'] == 'Kara'
    with pytest.raises(HTTPException) as e:
        login('Kara', 'wrong')
    assert e.value.status_code == 401


def test_named_accounts(box, monkeypatch):
    monkeypatch.setenv('TITANIC_SUPERVISORS', 'Jordan Lee:jordan-pass-1, Sam Rivera:sam-pass')
    out = login('  jordan   LEE ', 'jordan-pass-1')
    assert out['name'] == 'Jordan Lee' and api._sessions[out['token']] == {'role': 'supervisor', 'name': 'Jordan Lee'}
    for name, passcode in [('Jordan Lee', 'sam-pass'), ('Mallory', 'jordan-pass-1'), ('Jordan Lee', config.SUPERVISOR_PASSCODE),
                           ('', 'jordan-pass-1')]:
        with pytest.raises(HTTPException) as e:
            login(name, passcode)
        assert e.value.status_code == 401
    signed_in = [e['actor'] for e in box.system.audit.entries() if e['event'] == 'sign_in']
    assert signed_in == ['supervisor:Jordan Lee']


def test_default_passcode_refused_on_render(box, monkeypatch):
    monkeypatch.setenv('RENDER', 'true')
    monkeypatch.setattr(config, 'SUPERVISOR_PASSCODE', config.DEFAULT_SUPERVISOR_PASSCODE)
    with pytest.raises(HTTPException):
        login('Anyone', config.DEFAULT_SUPERVISOR_PASSCODE)
    monkeypatch.setenv('TITANIC_SUPERVISORS', f'Jordan Lee:{config.DEFAULT_SUPERVISOR_PASSCODE}')
    with pytest.raises(HTTPException):                 # not even as a named account's passcode
        login('Jordan Lee', config.DEFAULT_SUPERVISOR_PASSCODE)
    monkeypatch.setattr(config, 'SUPERVISOR_PASSCODE', 'a-private-passcode')
    monkeypatch.delenv('TITANIC_SUPERVISORS')
    assert login('Kara', 'a-private-passcode')['name'] == 'Kara'


def test_default_passcode_works_locally(box):
    assert not config.on_render()
    if config.SUPERVISOR_PASSCODE == config.DEFAULT_SUPERVISOR_PASSCODE:
        assert login('Local', config.DEFAULT_SUPERVISOR_PASSCODE)['name'] == 'Local'


@pytest.mark.parametrize('value, expected', [('true', True), ('1', True), ('', False), ('false', False)])
def test_render_detection(monkeypatch, value, expected):
    monkeypatch.setenv('RENDER', value)
    assert config.on_render() is expected
