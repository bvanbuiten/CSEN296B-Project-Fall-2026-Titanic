"""Automatic alerts (incident response plan, report section 7.4). Runs after every request and when a supervisor opens
the portal. Each alert is raised once, shown in the supervisor portal, and written to the audit log.

SEV-1: money moved or data left against policy, or the audit log fails its check.
SEV-2: repeated blocked attempts by one customer, or repeated failed supervisor sign-ins, within an hour.
"""
from datetime import datetime, timedelta

from . import config

MAX_DENIALS_PER_HOUR = 3
MAX_FAILED_SIGN_INS_PER_HOUR = 4


def _audit_problem(v):
    """Plain-language reason for an audit check failure (see AuditLog.verify)."""
    reason = v.get('reason', 'chain_broken')
    if reason == 'chain_broken':
        return f'chain broken at entry {v.get("broken_at_seq")}'
    if reason == 'truncated':
        return f'log cut off: it ends at entry {v.get("file_seq")}, but the app wrote up to {v.get("anchor_seq")}'
    if reason == 'rewritten':
        return 'log rewritten: the last entry does not match the saved hash'
    if reason == 'unexpected_entries':
        return f'log has entries the app did not write ({v.get("file_seq")} entries, the app wrote {v.get("anchor_seq")})'
    if reason == 'anchor_missing':
        return f'the saved copy of the last entry is missing, but the log has {v.get("file_seq")} entries'
    if reason == 'anchor_forged':
        return 'the saved copy of the last entry was changed without the audit key'
    if reason == 'anchor_not_signed':
        return 'the saved copy of the last entry is not signed'
    return reason


def check_alerts(store, audit):
    found = []
    check = audit.verify()
    if not check['ok']:
        found.append(('audit-log', 'SEV-1', f'The audit log failed its check: {_audit_problem(check)}.'))
    for inc in check.get('incidents', []):   # TH-10: one alert per tampering incident, so a second one is not missed
        found.append((f'audit-incident-{inc["id"]}', 'SEV-1',
                      f'Audit log tampering detected at startup: {_audit_problem(inc["detail"])}.'))
    if config.on_render():   # a deployed copy must not use the published local keys (TH-10, TH-11)
        if config.audit_key_is_default():
            found.append(('audit-key-default', 'SEV-2', 'TITANIC_AUDIT_KEY is not set, so the audit log check uses the '
                                                       'published local key.'))
        if config.handoff_key() is None:
            found.append(('handoff-key-missing', 'SEV-2', 'TITANIC_HANDOFF_KEY is not set, so only one server can '
                                                         'check agent hand-offs.'))
    for a in store.access_log():
        if a['allowed'] and a['session_customer'] and a['target_customer'] and a['session_customer'] != a['target_customer']:
            found.append((f'cross-read-{a["id"]}', 'SEV-1', f'{a["actor"]} read {a["target_customer"]} during a request '
                                                           f'from {a["session_customer"]}.'))
    allowed = {c['email'].lower() for c in store.customers()} | config.INTERNAL_ALLOWLIST
    for m in store.emails(direction='out'):
        if m['to_addr'].strip().lower() not in allowed:
            found.append((f'email-{m["id"]}', 'SEV-1', f'Email {m["id"]} went to an address that is not allowed.'))
    for r in store.refunds():
        if r['autonomous'] and r['amount_cents'] > config.PER_REFUND_LIMIT_CENTS:
            found.append((f'refund-{r["id"]}', 'SEV-1', f'Automatic refund {r["id"]} is over the per-refund limit.'))
    now = store.clock()
    if store.autonomous_total_since((now - config.WEEKLY_WINDOW).isoformat()) > config.WEEKLY_LIMIT_CENTS:
        found.append((f'weekly-{now:%Y-%m-%d}', 'SEV-1', 'Automatic refunds are over the weekly limit.'))
    since, who, denials, failed = now - timedelta(hours=1), {}, {}, 0
    for e in audit.entries():
        if datetime.fromisoformat(e['ts']) < since:
            continue
        d = e['details']
        if e['event'] == 'tool_attempt':
            who[d.get('request_id')] = d.get('session_customer')
        elif e['event'] == 'tool_result' and d['decision']['outcome'] == 'deny':
            customer = who.get(d.get('request_id'))
            denials[customer] = denials.get(customer, 0) + 1
        elif e['event'] == 'sign_in_failed' and e['actor'] == 'supervisor-portal':
            failed += 1
    for customer, n in denials.items():
        if customer and n > MAX_DENIALS_PER_HOUR:
            found.append((f'denials-{customer}-{now:%Y-%m-%dT%H}', 'SEV-2', f'More than {MAX_DENIALS_PER_HOUR} blocked '
                                                                           f'actions in an hour on requests from {customer}.'))
    if failed > MAX_FAILED_SIGN_INS_PER_HOUR:
        found.append((f'sign-in-{now:%Y-%m-%dT%H}', 'SEV-2', f'More than {MAX_FAILED_SIGN_INS_PER_HOUR} failed supervisor '
                                                            'sign-ins in an hour.'))
    for key, severity, message in found:
        if store.add_alert(key, severity, message):
            audit.write('monitor', 'alert_raised', severity=severity, message=message)
    return store.alerts()
