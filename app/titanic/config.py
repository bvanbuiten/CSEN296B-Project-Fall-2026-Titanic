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

# --- Request limits (TH-12) -----------------------------------------------------
# Each refund request or support email can cost several model calls, so each customer gets a fixed number per
# rolling hour. Counted separately, kept in SQLite, so a restart does not reset them.
MAX_REFUND_REQUESTS_PER_HOUR = 10
MAX_SUPPORT_EMAILS_PER_HOUR = 10
REQUEST_LIMIT_WINDOW = timedelta(hours=1)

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
DEFAULT_SUPERVISOR_PASSCODE = 'titanic-supervisor'   # published in the User Guide: local use only
SUPERVISOR_PASSCODE = os.environ.get('TITANIC_SUPERVISOR_PASSCODE', DEFAULT_SUPERVISOR_PASSCODE)


def on_render():
    """Render sets RENDER=true on every deployed service; the default passcode is refused there (TH-09)."""
    return os.environ.get('RENDER', '').strip().lower() not in ('', '0', 'false', 'no')


def supervisor_accounts():
    """Named supervisor accounts (TH-09) from TITANIC_SUPERVISORS, read on every call so a change needs no code edit.

    Format: "Jordan Lee:passcode-one, Sam Rivera:passcode-two" (a comma or new line between accounts; the
    passcode is everything after the last colon). Returns {name: passcode}. Empty when the setting is not
    set; then the single shared passcode (TITANIC_SUPERVISOR_PASSCODE) keeps working until accounts exist.
    """
    accounts = {}
    for entry in os.environ.get('TITANIC_SUPERVISORS', '').replace('\n', ',').split(','):
        name, sep, passcode = entry.strip().rpartition(':')
        name, passcode = ' '.join(name.split())[:40], passcode.strip()
        if sep and name and passcode:
            accounts[name] = passcode
    return accounts


def supervisor_passcode_refused(passcode):
    """True for a passcode that must never work here: the published default on a deployed (Render) instance."""
    return on_render() and passcode == DEFAULT_SUPERVISOR_PASSCODE

# --- Signing keys (TH-10, TH-11) ---------------------------------------------
# Both keys come from environment settings, which live outside the data folder, so someone who can
# edit the audit log and the database still cannot produce valid signatures.
DEFAULT_AUDIT_KEY = 'titanic-local-audit-key'   # public in this file: local use only


def audit_key():
    """Key that signs the saved audit anchor (TH-10). Set TITANIC_AUDIT_KEY on any deployed copy."""
    return (os.environ.get('TITANIC_AUDIT_KEY', '').strip() or DEFAULT_AUDIT_KEY).encode()


def audit_key_is_default():
    return not os.environ.get('TITANIC_AUDIT_KEY', '').strip()


def handoff_key():
    """Shared key for agent hand-offs (TH-11) from TITANIC_HANDOFF_KEY, so several servers can check each other's
    messages. None when not set: each process then makes its own random key, which never leaves it."""
    key = os.environ.get('TITANIC_HANDOFF_KEY', '').strip()
    return key.encode() if key else None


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

# --- What customers see. Internal gate/agent text never goes to customers. ----------
PUBLIC_REVIEW = 'A member of our support team is reviewing your request.'
PUBLIC_APPROVED = 'Approved under the refund policy.'
PUBLIC_DENIED = 'This request is not eligible under our refund policy.'
PUBLIC_SUP_APPROVED = 'Approved after review by a supervisor.'
PUBLIC_SUP_DENIED = 'A supervisor reviewed your request and did not approve it.'
PUBLIC_ESCALATION = {'R1': f'Refunds over {money(PER_REFUND_LIMIT_CENTS)} are reviewed by a member of our support team.'}