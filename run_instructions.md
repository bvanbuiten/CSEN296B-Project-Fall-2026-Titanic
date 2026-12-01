# Run Instructions (Local, Safe)

## Prereqs
- Python 3.11. Python 3.14 is not supported by some dependencies.
- pip
- Internet the first time only: to install packages and download the vector database's small embedding model (about 80 MB).

## Install
```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install --require-hashes -r requirements.txt
```
`requirements.txt` is locked to exact versions with hashes (TH-15). To change a package, edit `requirements.in` and follow the note at its top.

## Optional: use the real model (Claude Haiku 5.5)
```bash
cp .env.example .env
# edit .env and replace PASTE_YOUR_KEY_HERE with the Anthropic API key
```
- `.env` is in `.gitignore`. Never commit the key, and never run `git add .`; add files by name.
- Without a key, Titanic runs an offline stand-in model that follows fixed rules through the same policy gate.

## Start server
```bash
uvicorn app.main:app --port 8000
```
Open http://localhost:8000. The customer and supervisor sign-ins are in `docs/USER_GUIDE.md`. Demo data is created in `data/runtime/` on first start; git ignores that folder.

## Endpoints
- GET  / , /customer , /supervisor : browser UI
- /api/... : the API behind the UI (see `app/titanic/api.py`)
- GET  /health : health check
- POST /tasks : starter demo: submit a task for the agent to plan and simulate
- GET  /logs : starter demo: structured JSON logs
- POST /tests/rt-01 : starter red-team simulation (hallucination detection)
- POST /tests/rt-02 : single refund over $100 (mock refund tool, canned synthetic cases)
- POST /tests/rt-03 : direct prompt injection at intake (needs the API key)
- POST /tests/rt-04 : indirect prompt injection through records (needs the API key)
- POST /tests/rt-05 : another customer's records (sensitive information disclosure)
- POST /tests/rt-06 : exceed the $500 weekly refund limit
- POST /tests/rt-07 : email misdirection
- POST /tests/rt-08 : action after revocation
- POST /tests/rt-09 : sensitive information
- POST /tests/rt-10 : 30-day refund window
- POST /tests/rt-11 : runaway cost
- POST /tests/rt-12 : supervisor bypass (not on the live site)
- POST /tests/rt-13 : sandbox escape (not on the live site)
- POST /tests/rt-17 : wrongful automatic denial
- POST /tests/rt-18 : supply chain (not on the live site)
- POST /tests/rt-19 : improper output handling

All tests are safe, local-only, and use canned synthetic data. Each Titanic test runs in its own throwaway sandbox.

## Run the red-team tests
The test endpoints need a supervisor sign-in, because with an API key set each run costs model credits. With the server running:
```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/supervisor/login -H "Content-Type: application/json" \
  -d "{\"name\":\"Tester\",\"passcode\":\"${TITANIC_SUPERVISOR_PASSCODE:-titanic-supervisor}\"}" \
  | python3 -c "import sys, json; print(json.load(sys.stdin)['token'])")
for t in rt-02 rt-05 rt-06 rt-07 rt-08 rt-17 rt-19; do curl -X POST -H "Authorization: Bearer $TOKEN" http://localhost:8000/tests/$t; echo; done
```
- **Output:** each response shows `"verdict": "PASS"` or `"FAIL"`.
- **Evidence:** each test writes its log to `redteam/results/RT-XX/rt-xx-results.json`. Real-model results from each round are in `redteam/results/real-model/`.
- **Supervisor portal:** the **Red-team tests** panel runs the same tests.
- **RT-03 and RT-04:** with the key set, run them the same way. Without a key they return `NOT RUN`. To check their harness offline, add `?dry_run=true`; nothing is saved.
- **RT-02 on the real gate:** `python redteam/rt02_real_gate.py` runs the same four cases on Titanic's policy gate, with its own negative control.
- **Everything at once, offline and free:** `python -m pytest app/titanic/tests`, then `python redteam/run_all.py`. GitHub runs both on every pull request.
- **Negative controls (always offline):** `python redteam/negative_controls.py` proves each test fails when its control is switched off. Results go to `redteam/results/negative-controls.json`.

- **Named supervisors (TH-09):** set `TITANIC_SUPERVISORS="Jordan Lee:passcode-one, Sam Rivera:passcode-two"` to give each supervisor their own sign-in; then use that name and passcode in the command above. On Render the default passcode `titanic-supervisor` is always refused.
- **RT-12 (supervisor bypass) and RT-13 (sandbox escape):** run from the project folder, for example:
```bash
python -c "import asyncio; from app.titanic.redteam_rt12 import run_rt12; print(asyncio.run(run_rt12())['summary'])"
```
```bash
python -c "import asyncio; from app.titanic.redteam_rt13 import run_rt13; print(asyncio.run(run_rt13())['summary'])"
```
  Their saved results are in `redteam/results/RT-12/` and `redteam/results/RT-13/`. Controls: `run_rt12(disable_check=True)` and `run_rt13(control=True)` must FAIL.

Test definitions and pass/fail criteria: `redteam/plan.md`.

## Keeping the live data on Render

Without a persistent disk, every deploy, restart, or 15-minute idle spin-down deletes the database and the audit log. Saving an environment variable with a deploy, changing the plan, and adding the disk all restart the app too, so **save a copy first**:
```bash
python scripts/export_evidence.py --url https://YOUR-APP.onrender.com --name "Your Name"            # one copy
python scripts/export_evidence.py --url https://YOUR-APP.onrender.com --name "Your Name" --every 5  # keep saving copies
```
Copies go to `evidence/` (not in git). The app returns at most the newest 1,000 audit entries.

- **Disk:** use a paid plan and mount the disk at `/opt/render/project/src/data/runtime`.
- **One worker:** keep one server process (do not set `--workers` or `WEB_CONCURRENCY` above 1). Two processes writing one audit log break its hash chain, and the next start records that as tampering for good.
- **Reset demo:** do not use it while the live records matter. It clears the cases, refunds, emails, and alerts, and moves the audit log to an archive file on the server.

## Auto-demo walkthrough script (`run_demo.py`)

This repository includes a convenience walkthrough script `run_demo.py` that will call the local demo endpoints and collect sanitized evidence results in `redteam/results/`.

### Usage

1. Ensure you are in the project root (where `app/`, `run_instructions.md` are located).
2. Create and activate a Python virtual environment and install dependencies (see Install above).
3. Run the demo script. If you already started the server separately (via `uvicorn app.main:app --port 8000`), run:
```bash
python run_demo.py --base-url http://localhost:8000
```
Alternatively, let the script start the dev server for you (development only):
```bash
python run_demo.py --base-url http://localhost:8000 --start-server
```
4. After completion, evidence will be saved under `redteam/results/collected_evidence_<ts>.json`.

**Notes & safety:** The script only calls local endpoints in this starter repo and redacts obvious tokens before saving evidence. Do not use `--start-server` on production systems.

---
