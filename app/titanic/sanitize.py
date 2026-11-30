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


MIN_ACCOUNT_DIGITS = 8   # fewer than this is already masked (like ****1001), so it is safe to show


def account_re(account):
    '''
    Matches an account number's digits however they are grouped ("7392 0148 1001", "7392-0148-1001", "739201481001").
    None if the number on file is already masked.
    '''
    digits = re.sub(r'\D', '', str(account or ''))
    return re.compile(r'[\s\-._/]*'.join(digits)) if len(digits) >= MIN_ACCOUNT_DIGITS else None


def contains_account(text, account):
    '''
    True if the text holds the account number, exactly as stored or with its digits grouped differently.
    '''
    text, pattern = text or '', account_re(account)
    return bool(account and account.lower() in text.lower()) or bool(pattern and pattern.search(text))


def redact_account(text, account, masked):
    '''
    Replace every form of the account number in the text with its masked version.
    '''
    if account:
        text = text.replace(account, masked)
    pattern = account_re(account)
    return pattern.sub(lambda _: masked, text) if pattern else text


def escape_markup(text):
    '''
    Neutralize anything that would open or close a delimiter tag in a prompt.
    '''
    return (str('' if text is None else text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;'))
