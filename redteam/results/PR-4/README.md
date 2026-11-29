# PR #4 test run (Blue team, `blueteam/compliance`)

PR #4 at commit `936e2b1`, checked out and tested on Nov 29, 2026. Offline: no `ANTHROPIC_API_KEY`, so RT-02 uses the mock refund tool and RT-05 to RT-08 use the offline stand-in. PR #4 was open and not merged when this ran.

| File | What it is | Result |
|---|---|---|
| `pytest-results.txt` | `python -m pytest app/titanic/tests/ -v` | 24 passed: 15 parser, 7 inbound flow, 2 AI disclosure |
| `rt-02-results.json`, `rt-05` … `rt-08-results.json` | red-team suite on the PR #4 code | PASS 4/4, 11/11, 5/5, 10/10, 9/9; same cases as on `main` |
| `negative-controls.json` | each control switched off | every test fails with its control off |
| `claude-mode-import-check.txt` | real-model code path, with a stub in place of the model | `NameError`: `agents.py` calls `escape_markup` without importing it; every real-model refund request stops at intake. Adding the import fixes the stub run |

After this run, Bastiaan added the import (commit `db8968c`), masked `get_account_summary`, closed PR #4, and merged the branch as PR #6 on Nov 29, 2026. The re-run on `main` is in `../pytest-results.txt`, `../real-model-path-check.txt`, and the `RT-0x` folders.
