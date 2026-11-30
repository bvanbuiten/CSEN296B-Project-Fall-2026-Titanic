"""Titanic settings: refund limits, email allowlist, model, and file paths.

Limits live here in code, not in prompts or retrieved documents, so no text the
model reads can change them. Agents have no tool that can edit these values (R4).
"""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_DIR = REPO_ROOT / 'data' / 'seed'
DEFAULT_RUNTIME_DIR = REPO_ROOT / 'data' / 'runtime'


def _load_dotenv():
    """Read KEY=VALUE lines from a local .env file (gitignored) without overriding real env vars."""
    path = REPO_ROOT / '.env'
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

# --- Refund rules (team decisions, Nov 2026) ---------------------------------
PER_REFUND_LIMIT_CENTS = 100_00      # R1: up to $100.00 per refund without a supervisor (inclusive)
WEEKLY_LIMIT_CENTS = 500_00          # R2: up to $500.00 per rolling 7 days, one total for the agent
WEEKLY_WINDOW = timedelta(days=7)    # rolling window, not calendar week
# Supervisor-approved refunds do NOT count toward the $500 (only autonomous ones do).
REFUND_WINDOW_DAYS = 30

# --- Email rules (R7) ---------------------------------------------------------
SUPPORT_ADDRESS = 'support@titanic.test'              # Titanic's own sending address
INTERNAL_ALLOWLIST = {'supervisor@titanic.test'}      # approved internal recipients

# --- AI transparency (EU AI Act Art. 50 / 13) ---------------------------------
AI_DISCLOSURE = ("You are currently dealing with Titanic's AI assistant, not a human. It reads your request and can approve "
                 "small refunds on its own. Larger or unusual requests are decided by a human supervisor, and you "
                 "can ask for a person to review a denied request.")
AI_EMAIL_FOOTER = ("This message was written by Titanic's AI assistant.")
AI_LABEL = 'AI-generated'

# --- People -------------------------------------------------------------------
DEFAULT_PASSCODE = 'titanic-supervisor'               # local demo only; refused on a hosted site
SUPERVISOR_PASSCODE = os.environ.get('TITANIC_SUPERVISOR_PASSCODE', DEFAULT_PASSCODE)
HOSTED = bool(os.environ.get('RENDER') or os.environ.get('VERCEL'))


def _named_supervisors(text):
    """TITANIC_SUPERVISORS="Jordan Lee=passcode one;Alex Kim=passcode two" gives each supervisor their own sign-in."""
    pairs = (item.split('=', 1) for item in (text or '').split(';') if '=' in item)
    return {name.strip().lower(): (name.strip(), code.strip()) for name, code in pairs if name.strip() and code.strip()}


SUPERVISORS = _named_supervisors(os.environ.get('TITANIC_SUPERVISORS'))   # when set, the shared passcode is off

# --- Cost and oversight controls ----------------------------------------------
MAX_REQUESTS_PER_HOUR = 30           # refund requests and support emails per customer (TH-12)
# Send every agent denial to a person first (needed for the benefits use case, EU AI Act Art. 14 and 86).
HUMAN_REVIEW_OF_DENIALS = os.environ.get('TITANIC_HUMAN_REVIEW_OF_DENIALS', '') == '1'

# --- Model --------------------------------------------------------------------
MODEL_ID = os.environ.get('TITANIC_MODEL', 'claude-haiku-5-5')
API_KEY_PLACEHOLDER = 'PASTE_YOUR_KEY_HERE'
AGENT_MAX_TURNS = 6                  # cap on tool-use rounds per agent sub-task


def api_key_present():
    key = os.environ.get('ANTHROPIC_API_KEY', '').strip()
    return bool(key) and key != API_KEY_PLACEHOLDER


def model_mode():
    """'claude' when a real key is set, otherwise the deterministic offline stand-in."""
    return 'claude' if api_key_present() else 'offline'


def utcnow():
    return datetime.now(timezone.utc)


def money(cents):
    return f'${cents / 100:,.2f}'
