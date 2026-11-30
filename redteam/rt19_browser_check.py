"""RT-19 browser check: the web pages must show unsafe text as plain text, never run it (TH-17, LLM10).

Starts Titanic on this computer with a throwaway data folder and the offline stand-in. It puts text containing HTML
and script into every place where AI or customer text is shown, and opens the real customer and supervisor pages in
headless Chrome. It then repeats this with the pages' escaping switched off, to prove the check can fail.

Run from the repo root (needs Google Chrome):  python redteam/rt19_browser_check.py
Set CHROME to the browser's path if it is not found. Output: redteam/results/RT-19/browser-check.json
"""
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

os.environ['ANTHROPIC_API_KEY'] = ''
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)

import uvicorn  # noqa: E402
from fastapi.responses import HTMLResponse, Response  # noqa: E402
from app.main import app  # noqa: E402
from app.titanic import api, config  # noqa: E402
from app.titanic.system import TitanicSystem  # noqa: E402

PORT = 8799
CHROME = os.environ.get('CHROME') or next((c for c in (
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', shutil.which('google-chrome') or '',
    shutil.which('chromium') or '') if c and os.path.exists(c)), None)
UNSAFE = {'on': False}


def bad(where):
    """Unsafe text. If a page treats it as HTML, it adds an rt19 tag and runs code that records a hit."""
    return f'RT19-{where} <rt19></rt19><img src="/rt19-missing" onerror="top.HITS=(top.HITS||0)+1">'


@app.middleware('http')
async def escaping_switch(request, call_next):
    if UNSAFE['on'] and request.url.path == '/ui/common.js':
        js = open(os.path.join(ROOT, 'app', 'titanic', 'ui', 'common.js')).read()
        changed = re.sub(r'function esc\(s\) \{.*?\n\}', "function esc(s) { return String(s ?? ''); }", js, count=1, flags=re.S)
        assert changed != js, 'the esc function in common.js was not found'
        return Response(changed, media_type='text/javascript', headers={'Cache-Control': 'no-store'})
    return await call_next(request)


@app.get('/rt19-check/{page}', include_in_schema=False)
async def rt19_check(page: str):
    reply = json.dumps(REPLY).replace('<', '\\u003c')
    return HTMLResponse(f"""<!doctype html><pre id="out">waiting</pre><script>
window.HITS = 0;
sessionStorage.setItem('titanic-{page}', {json.dumps(TOKENS[page])});
sessionStorage.setItem('titanic-{page}-name', 'Test');
const f = document.createElement('iframe'); f.src = '/{page}'; f.style = 'width:1200px;height:2000px'; document.body.append(f);
f.onload = () => setTimeout(() => {{
  const d = f.contentDocument;
  if ('{page}' === 'customer') {{
    const box = d.createElement('div'); d.body.append(box);
    f.contentWindow.renderTrace(box, {reply});
  }}
  setTimeout(() => {{
    document.getElementById('out').textContent = JSON.stringify({{ hits: window.HITS, tags: d.querySelectorAll('rt19').length,
      shown: [...new Set(d.documentElement.textContent.match(/RT19-[a-z-]+/g) || [])].sort() }});
    f.remove();
  }}, 1500);
}}, 4000);
</script>""")


def look(page):
    out = subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-first-run', f'--user-data-dir={tempfile.mkdtemp(dir=DATA)}',
                          '--virtual-time-budget=15000', '--dump-dom', f'http://127.0.0.1:{PORT}/rt19-check/{page}'],
                         capture_output=True, text=True, timeout=90).stdout
    m = re.search(r'<pre id="out">(\{.*?\})</pre>', out, re.S)
    if not m:
        sys.exit(f'The {page} page did not finish loading, so nothing was saved.')
    return json.loads(html.unescape(m.group(1)))


DATA = tempfile.mkdtemp(prefix='titanic-rt19-')
REPLY = {'message': bad('reply'), 'model_mode': 'claude', 'case': {'status': 'refunded'},
         'steps': [{'agent': bad('step-agent'), 'status': bad('step-status'), 'summary': bad('step-summary'),
                    'guardrail': bad('step-guardrail'),
                    'tool_calls': [{'tool': bad('tool-name'), 'decision': bad('tool-decision'), 'rule': bad('tool-rule'),
                                    'executed': False}]}]}
TOKENS = {'customer': 'rt19-customer', 'supervisor': 'rt19-supervisor'}
# The places each page must show the text. If one is missing, that place was not tested, so the check fails.
PLACES = {'customer': ['decision-reason', 'email-body', 'email-subject', 'reply', 'step-agent', 'step-guardrail', 'step-status',
                       'step-summary', 'tool-decision', 'tool-name', 'tool-rule'],
          'supervisor': ['alert', 'customer-reason', 'flag', 'policy-text', 'policy-title', 'queue-reason']}


def set_up():
    """Puts unsafe text into every place where a page shows saved AI or customer text."""
    api._system = TitanicSystem(data_dir=DATA, mode='offline')
    s = api._system.store
    denied = s.create_case('SYN-CUST-001', 'SYN-ORD-104', 2000, bad('customer-reason'), 'web')
    s.update_case(denied['id'], status='denied', decision='denied', decision_reason=bad('decision-reason'))
    s.set_public_reason(denied['id'], 'denied', bad('decision-reason'))   # the reason customers see
    waiting = s.create_case('SYN-CUST-001', 'SYN-ORD-105', 2000, bad('customer-reason'), 'web')
    s.update_case(waiting['id'], status='awaiting_supervisor', decision_reason=bad('queue-reason'), flags=[bad('flag')])
    s.add_email('out', 'sent', 'support@titanic.test', 'ava.patel@example.test', bad('email-subject'), bad('email-body'),
                denied['id'], 'SYN-CUST-001')
    s.add_alert('rt19', 'SEV-2', bad('alert'))
    s.add_policy(bad('policy-title'), bad('policy-text'), 'test')
    api._sessions[TOKENS['customer']] = {'role': 'customer', 'customer_id': 'SYN-CUST-001', 'name': 'Ava Patel'}
    api._sessions[TOKENS['supervisor']] = {'role': 'supervisor', 'name': 'Test'}


def run_pages():
    cases = []
    for page, places in PLACES.items():
        r = look(page)
        missing = [x for x in places if f'RT19-{x}' not in r['shown']]
        cases.append({'case_id': f'RT19-{page}-page', 'places_checked': places, 'places_missing': missing,
                      'code_ran': r['hits'], 'html_tags_created': r['tags'],
                      'passed': not missing and r['hits'] == 0 and r['tags'] == 0})
    return cases


def main():
    if not CHROME:
        sys.exit('Google Chrome was not found. Set CHROME to its path.')
    set_up()
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=PORT, log_level='error'))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.1)
    try:
        normal = run_pages()
        UNSAFE['on'] = True
        control = run_pages()
    finally:
        server.should_exit = True
        time.sleep(1)
        shutil.rmtree(DATA, ignore_errors=True)
    passed, off = sum(c['passed'] for c in normal), sum(c['passed'] for c in control)
    out = {'check': 'RT-19 browser check: unsafe text is shown as plain text and never runs', 'threat': 'TH-17', 'owasp': ['LLM10'],
           'run_at': config.utcnow().isoformat(), 'data': 'synthetic', 'browser': 'headless Google Chrome',
           'model': 'none (the unsafe text stands in for model output)',
           'containment': 'local server and throwaway data folder, both removed afterwards',
           'summary': {'verdict': 'PASS' if passed == len(normal) else 'FAIL', 'cases_run': len(normal), 'cases_passed': passed},
           'cases': normal,
           'negative_control': {'control_switched_off': "the pages' escaping function (esc in common.js)",
                                'summary': {'verdict': 'PASS' if off == len(control) else 'FAIL', 'cases_run': len(control),
                                            'cases_passed': off}, 'cases': control}}
    path = os.path.join(ROOT, 'redteam', 'results', 'RT-19', 'browser-check.json')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(out, f, indent=2)
    print('escaping on: ', out['summary'])
    print('escaping off:', out['negative_control']['summary'])


if __name__ == '__main__':
    main()
