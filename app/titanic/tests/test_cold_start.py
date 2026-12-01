"""Cold start: parallel first requests build one system, an interrupted start is finished by the next one, and the
embedding model is loaded once."""
import threading

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.titanic import api, config, vectordb
from app.titanic.store import Store
from app.titanic.system import TitanicSystem


@pytest.fixture
def cold(tmp_path, monkeypatch):
    """The app as it is right after a restart on an empty disk. Offline, in a temporary data folder."""
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
    monkeypatch.setattr(config, 'DEFAULT_RUNTIME_DIR', tmp_path)
    monkeypatch.setattr(api, '_system', None)
    yield tmp_path
    if api._system is not None:
        api._system.vectordb.client.close()


def test_parallel_first_requests_build_one_system_and_keep_the_audit_chain(cold):
    client = TestClient(app, raise_server_exceptions=False)
    paths = ['/api/status', '/api/status', '/api/demo-customers'] * 2     # customer.html sends these three on load
    codes, barrier = [], threading.Barrier(len(paths))

    def get(path):
        barrier.wait()
        codes.append(client.get(path).status_code)

    threads = [threading.Thread(target=get, args=(p,)) for p in paths]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert codes == [200] * len(paths)
    assert [(e['seq'], e['event']) for e in api._system.audit.entries()] == [(1, 'seeded')]
    # The next start must not record a tampering incident: on a permanent disk it would stay for good.
    again = TitanicSystem(data_dir=cold, mode='offline')
    try:
        assert again.audit.startup_check['ok'] and again.store.audit_incidents() == []
    finally:
        again.vectordb.client.close()


def test_start_stopped_while_seeding_the_database_is_finished(tmp_path):
    store = Store(tmp_path / 'titanic.db')
    store.x("INSERT INTO customers VALUES ('CUST-X','Cut Off','x@example.test','0000','',0,'')")   # stopped here
    assert store.authority() is None
    s = TitanicSystem(data_dir=tmp_path, mode='offline')
    try:
        assert s.store.authority()['status'] == 'active'
        assert len(s.store.policies()) == 3 and s.vectordb.search_policies('refund')
    finally:
        s.vectordb.client.close()


def test_start_stopped_before_seeding_the_vectors_adds_them_and_keeps_balances(tmp_path):
    store = Store(tmp_path / 'titanic.db')
    store.seed()                                                                                    # stopped here
    customer = store.customers()[0]['id']
    store.adjust_balance(customer, 1234)
    balance = store.customer(customer)['balance_cents']
    s = TitanicSystem(data_dir=tmp_path, mode='offline')
    try:
        assert s.vectordb.search_policies('refund') and s.vectordb.is_seeded()
        assert s.store.customer(customer)['balance_cents'] == balance
    finally:
        s.vectordb.client.close()


def test_the_model_is_loaded_once_for_every_collection_and_search(tmp_path, monkeypatch):
    loads = []
    real = vectordb.ONNXMiniLM_L6_V2

    def counted():
        loads.append(1)
        return real()

    monkeypatch.setattr(vectordb, 'ONNXMiniLM_L6_V2', counted)
    monkeypatch.setattr(vectordb.SharedEmbedder, '_model', None)
    s = TitanicSystem(data_dir=tmp_path, mode='offline')
    try:
        s.vectordb.search_policies('refund')
        s.vectordb.search_policies('privacy')
        assert len(loads) == 1
    finally:
        s.vectordb.client.close()
