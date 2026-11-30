"""Run every red-team test offline (no API key, no cost) and stop with an error if any fails. GitHub runs this on every change.

Nothing is saved. To save evidence, run a test from the supervisor portal. Run from the repo root:  python redteam/run_all.py
"""
import asyncio
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.titanic import config, redteam  # noqa: E402
from app.titanic.all_tests import ALL_TESTS  # noqa: E402
import rt02_real_gate  # noqa: E402


async def main():
    config.model_mode = lambda: 'offline'
    gate, _ = rt02_real_gate.run(config.PER_REFUND_LIMIT_CENTS)
    results = {'RT-02 (real gate)': gate,
               'RT-03 (offline check of the test itself)': (await redteam.run_rt03(allow_offline=True))['summary'],
               'RT-04 (offline check of the test itself)': (await redteam.run_rt04(allow_offline=True))['summary']}
    for test_id, runner in ALL_TESTS.items():
        if test_id not in ('rt-03', 'rt-04'):
            results[test_id.upper()] = (await runner())['summary']
    for name, s in results.items():
        print(f'{s["verdict"]:5s} {s["cases_passed"]}/{s["cases_run"]}  {name}')
    return all(s['verdict'] == 'PASS' for s in results.values())


if __name__ == '__main__':
    sys.exit(0 if asyncio.run(main()) else 1)
