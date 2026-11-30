"""RT-12 and RT-13 change things for the whole app while they run, so they must never run on the live site."""
import asyncio

import pytest

from app import main
from app.titanic.all_tests import ALL_TESTS, LOCAL_ONLY


@pytest.mark.parametrize('test_id', LOCAL_ONLY)
def test_never_runs_on_render(test_id, monkeypatch):
    async def must_not_run(**_):
        raise AssertionError('the test ran on the live site')
    monkeypatch.setitem(ALL_TESTS, test_id, must_not_run)
    monkeypatch.setenv('RENDER', 'true')
    result = asyncio.run(main._run_titanic_test(test_id))
    assert result['status'] == 'skipped' and result['summary']['verdict'] == 'NOT RUN'


def test_local_only_covers_rt12_and_rt13():
    assert set(LOCAL_ONLY) == {'rt-12', 'rt-13'}
