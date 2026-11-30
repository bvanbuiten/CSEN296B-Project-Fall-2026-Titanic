"""A closed sandbox shuts its vector database down, so a long test run does not run out of threads."""
import pytest

from app.titanic.redteam import Sandbox


def test_close_shuts_down_every_database_the_sandbox_opened():
    box = Sandbox(mode='offline')
    first = box.system.vectordb
    second = box.restart().vectordb
    assert first.search_policies('refund') and second.search_policies('refund')
    box.close()
    for db in (first, second):
        with pytest.raises(Exception):
            db.search_policies('refund')
    box.close()     # closing twice is harmless


def test_closing_one_sandbox_leaves_another_working():
    a, b = Sandbox(mode='offline'), Sandbox(mode='offline')
    a.close()
    assert b.system.vectordb.search_policies('refund')
    b.close()
