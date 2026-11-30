# titanic/sanitize.py
import re

# Wording that only appears in internal gate/agent text, never in text meant for a customer.
INTERNAL_RE = re.compile(
    r'supervisor-review|refund-agent|prompt injection|code screen|guardrail|policy gate|7-day|rolling 7'
    r'|weekly (?:limit|total|cap|budget)|autonomous (?:refund|total|limit|budget)|flagged at intake'
    r'|per-refund limit|authority (?:was )?revoked|instruction_override|fake_authority|limit_change|data_exfiltration',
    re.I)
# 8+ digits in a row (or grouped like 1234 5678 9012): could be an account number. IDs like CASE-12345678 are ignored.
LONG_DIGITS_RE = re.compile(r'(?<![\w-])\d{8,17}(?!\w)|(?<![\w-])(?:\d{4}[ -]){2,}\d{1,4}(?!\w)')


def safe_for_customer(text):
    '''
    True if the text has no internal rule/system wording and nothing that looks like an account number.
    '''
    text = text or ''
    return not INTERNAL_RE.search(text) and not LONG_DIGITS_RE.search(text)


def escape_markup(text):
    '''
    Neutralize anything that would open or close a delimiter tag in a prompt.
    '''
    return (str('' if text is None else text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;'))
