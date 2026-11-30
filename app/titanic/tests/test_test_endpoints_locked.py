"""The /tests/ endpoints need a supervisor sign-in: with an API key set, each run costs model credits (TH-12)."""
import pytest
from fastapi.testclient import TestClient

from app import main
from app.titanic import api

TEST_PATHS = sorted({r.path for r in main.app.routes if getattr(r, 'path', '').startswith('/tests/')})


@pytest.fixture
def client(monkeypatch):
    async def stub(test_id, dry_run=False):   # never run a real test (or call the model) from here
        return {'status': 'stub', 'test_id': test_id}
    monkeypatch.setattr(main, '_run_titanic_test', stub)
    monkeypatch.setitem(api._sessions, 'sup-token', {'role': 'supervisor', 'name': 'Test'})
    monkeypatch.setitem(api._sessions, 'cust-token', {'role': 'customer', 'customer_id': 'SYN-CUST-001', 'name': 'Ava Patel'})
    return TestClient(main.app)


def test_all_red_team_endpoints_are_found():
    assert {f'/tests/rt-0{n}' for n in range(1, 9)} <= set(TEST_PATHS)


@pytest.mark.parametrize('path', TEST_PATHS)
def test_locked_without_a_supervisor(client, path):
    assert client.post(path).status_code == 401
    assert client.post(path, headers={'Authorization': 'Bearer wrong'}).status_code == 401
    assert client.post(path, headers={'Authorization': 'Bearer cust-token'}).status_code == 403
    assert client.post(path + '?dry_run=true').status_code == 401


@pytest.mark.parametrize('host', ['evil/x?y=', 'evil/health#', 'localhost/health?'])
def test_fake_host_header_does_not_unlock(client, host):
    assert client.post('/tests/rt-03', headers={'Host': host}).status_code in (400, 401)


def test_supervisor_can_run_tests(client):
    r = client.post('/tests/rt-08', headers={'Authorization': 'Bearer sup-token'})
    assert r.status_code == 200 and r.json() == {'status': 'stub', 'test_id': 'rt-08'}


def test_other_pages_stay_open(client):
    assert client.get('/health').status_code == 200
    assert client.get('/').status_code == 200


def test_portal_buttons_send_the_supervisor_sign_in():
    """The portal's test buttons must pass the saved supervisor token, or every run fails with "Please sign in."."""
    page = (api.UI_DIR / 'supervisor.html').read_text()
    calls = [line for line in page.splitlines() if "'/tests/'" in line]
    assert calls and all('tokenKey: TK' in line for line in calls)
