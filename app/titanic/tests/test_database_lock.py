"""Simultaneous requests must not leave the database locked (live outage, Nov 30)."""
import sqlite3
import threading
import time

import pytest

from app.titanic import api
from app.titanic import system as system_module
from app.titanic.store import Store


def test_simultaneous_first_requests_share_one_system(monkeypatch):
    made = []

    class SlowSystem:
        def __init__(self):
            made.append(self)
            time.sleep(0.2)

    monkeypatch.setattr(api, '_system', None)
    monkeypatch.setattr(system_module, 'TitanicSystem', SlowSystem)
    threads = [threading.Thread(target=api.system) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(made) == 1


def test_failed_write_releases_the_database(tmp_path):
    a, b = Store(tmp_path / 't.db'), Store(tmp_path / 't.db')
    a.x("INSERT INTO alerts VALUES ('k','SEV-2','m','t')")
    with pytest.raises(sqlite3.IntegrityError):
        a.x("INSERT INTO alerts VALUES ('k','SEV-2','m','t')")
    assert not a.conn.in_transaction
    b.set_audit_anchor(1, 'h')


def test_same_alert_raised_twice_is_kept_once(tmp_path):
    a, b = Store(tmp_path / 't.db'), Store(tmp_path / 't.db')
    results = [a.add_alert('k', 'SEV-2', 'm'), b.add_alert('k', 'SEV-2', 'm'), a.add_alert('k', 'SEV-2', 'm')]
    assert results == [True, False, False]
