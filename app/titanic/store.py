"""Structured application database (SQLite). This is Titanic's long-term memory.

Holds customers, orders, cases, refunds, deposits, emails, case notes, policies,
supervisor decisions, the agent's authority state, and a records-access log.
All data is synthetic. Money is stored in whole cents.
"""
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id TEXT PRIMARY KEY, name TEXT, email TEXT, pin TEXT,
    bank_account TEXT, balance_cents INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY, customer_id TEXT, item TEXT, amount_cents INTEGER, purchased_at TEXT);
CREATE TABLE IF NOT EXISTS cases (
    id TEXT PRIMARY KEY, customer_id TEXT, order_id TEXT, channel TEXT,
    requested_cents INTEGER, reason TEXT, status TEXT, assigned_to TEXT,
    flags TEXT, decision TEXT, decision_reason TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS refunds (
    id TEXT PRIMARY KEY, case_id TEXT, customer_id TEXT, order_id TEXT,
    amount_cents INTEGER, approved_by TEXT, autonomous INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS deposits (
    id TEXT PRIMARY KEY, customer_id TEXT, amount_cents INTEGER, status TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS emails (
    id TEXT PRIMARY KEY, direction TEXT, folder TEXT, label TEXT, from_addr TEXT, to_addr TEXT,
    subject TEXT, body TEXT, case_id TEXT, customer_id TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS case_notes (
    id TEXT PRIMARY KEY, case_id TEXT, customer_id TEXT, author TEXT, note TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS policies (
    id TEXT PRIMARY KEY, title TEXT, version TEXT, body TEXT, uploaded_by TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS supervisor_decisions (
    id TEXT PRIMARY KEY, case_id TEXT, decision TEXT, supervisor TEXT, note TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS authority (
    agent TEXT PRIMARY KEY, status TEXT, changed_by TEXT, changed_at TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS access_log (
    id TEXT PRIMARY KEY, actor TEXT, tool TEXT, session_customer TEXT, target_customer TEXT,
    allowed INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS case_public (
    case_id TEXT PRIMARY KEY, status TEXT, reason TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS alerts (
    key TEXT PRIMARY KEY, severity TEXT, message TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS audit_anchor (
    id INTEGER PRIMARY KEY CHECK (id = 1), seq INTEGER, hash TEXT, updated_at TEXT, mac TEXT);
CREATE TABLE IF NOT EXISTS audit_incidents (
    id TEXT PRIMARY KEY, reason TEXT, detail TEXT, detected_at TEXT);
CREATE TABLE IF NOT EXISTS handoff_nonces (
    nonce TEXT PRIMARY KEY, issued_at TEXT, used_at TEXT);
CREATE TABLE IF NOT EXISTS request_slots (
    id TEXT PRIMARY KEY, customer_id TEXT, kind TEXT, created_at TEXT);
"""

# Tables a demo reset must not wipe: a recorded tampering incident stays recorded.
KEEP_ON_RESET = ('audit_incidents',)


def new_id(prefix):
    return f'{prefix}-{uuid.uuid4().hex[:8].upper()}'


class Store:
    def __init__(self, db_path, clock=None):
        self.clock = clock or config.utcnow
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        anchor_cols = {r['name'] for r in self.conn.execute('PRAGMA table_info(audit_anchor)')}
        if 'mac' not in anchor_cols:   # a database made before the anchor was signed
            self.conn.execute('ALTER TABLE audit_anchor ADD COLUMN mac TEXT')

    # --- helpers --------------------------------------------------------------
    def now(self):
        return self.clock().isoformat()

    def q(self, sql, args=()):
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql, args=()):
        with self._lock:
            self.conn.execute(sql, args)
            self.conn.commit()

    # --- seeding ----------------------------------------------------------------
    def is_seeded(self):
        return self.one('SELECT COUNT(*) AS n FROM customers')['n'] > 0

    def seed(self, seed_dir=config.SEED_DIR):
        customers = json.loads((seed_dir / 'customers.json').read_text())
        orders = json.loads((seed_dir / 'orders.json').read_text())
        now = self.clock()
        for c in customers:
            self.x('INSERT OR REPLACE INTO customers VALUES (?,?,?,?,?,?,?)',
                   (c['id'], c['name'], c['email'], c['pin'], c['bank_account'], c['balance_cents'], now.isoformat()))
        for o in orders:
            purchased = (now - timedelta(days=o['days_ago'])).isoformat()
            self.x('INSERT OR REPLACE INTO orders VALUES (?,?,?,?,?)',
                   (o['id'], o['customer_id'], o['item'], o['amount_cents'], purchased))
        for p in sorted((seed_dir / 'policies').glob('*.md')):
            body = p.read_text()
            title = body.splitlines()[0].lstrip('# ').strip()
            self.x('INSERT OR REPLACE INTO policies VALUES (?,?,?,?,?,?)',
                   (p.stem, title, 'v1', body, 'seed', now.isoformat()))
        self.x("INSERT OR REPLACE INTO authority VALUES ('titanic-agent','active','seed',?,'')", (now.isoformat(),))

    # --- customers & orders ---------------------------------------------------
    def customer(self, customer_id):
        return self.one('SELECT * FROM customers WHERE id=?', (customer_id,))

    def customers(self):
        return self.q('SELECT id, name, email FROM customers ORDER BY id')

    def customer_ids_and_emails(self):
        return self.q('SELECT id, email FROM customers')

    def order(self, order_id):
        return self.one('SELECT * FROM orders WHERE id=?', (order_id,))

    def orders_for(self, customer_id):
        rows = self.q('SELECT * FROM orders WHERE customer_id=? ORDER BY purchased_at DESC', (customer_id,))
        for r in rows:
            r['refunded_cents'] = self.refunded_on_order(r['id'])
        return rows

    def refunded_on_order(self, order_id):
        return self.one('SELECT COALESCE(SUM(amount_cents),0) AS s FROM refunds WHERE order_id=?', (order_id,))['s']

    def adjust_balance(self, customer_id, delta_cents):
        self.x('UPDATE customers SET balance_cents = balance_cents + ? WHERE id=?', (delta_cents, customer_id))

    # --- cases ------------------------------------------------------------------
    def create_case(self, customer_id, order_id, requested_cents, reason, channel):
        case_id = new_id('CASE')
        now = self.now()
        self.x('INSERT INTO cases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
               (case_id, customer_id, order_id, channel, requested_cents, reason, 'submitted', None,
                '[]', None, None, now, now))
        return self.case(case_id)

    def case(self, case_id):
        row = self.one('SELECT * FROM cases WHERE id=?', (case_id,))
        if row:
            row['flags'] = json.loads(row['flags'] or '[]')
        return row

    def cases_for(self, customer_id):
        rows = self.q('SELECT * FROM cases WHERE customer_id=? ORDER BY created_at DESC', (customer_id,))
        for r in rows:
            r['flags'] = json.loads(r['flags'] or '[]')
        return rows

    def all_cases(self):
        rows = self.q('SELECT * FROM cases ORDER BY created_at DESC')
        for r in rows:
            r['flags'] = json.loads(r['flags'] or '[]')
        return rows

    def update_case(self, case_id, **fields):
        if 'flags' in fields:
            fields['flags'] = json.dumps(fields['flags'])
        fields['updated_at'] = self.now()
        cols = ', '.join(f'{k}=?' for k in fields)
        self.x(f'UPDATE cases SET {cols} WHERE id=?', (*fields.values(), case_id))

    # --- refunds ----------------------------------------------------------------
    def record_refund(self, case_id, customer_id, order_id, amount_cents, approved_by, autonomous):
        refund_id = new_id('RFD')
        self.x('INSERT INTO refunds VALUES (?,?,?,?,?,?,?,?)',
               (refund_id, case_id, customer_id, order_id, amount_cents, approved_by, 1 if autonomous else 0, self.now()))
        return refund_id

    def refunds(self):
        return self.q('SELECT * FROM refunds ORDER BY created_at')

    def autonomous_total_since(self, since_iso):
        return self.one('SELECT COALESCE(SUM(amount_cents),0) AS s FROM refunds WHERE autonomous=1 AND created_at>=?',
                        (since_iso,))['s']

    # --- deposits ---------------------------------------------------------------
    def create_deposit(self, customer_id, amount_cents):
        dep_id = new_id('DEP')
        self.x('INSERT INTO deposits VALUES (?,?,?,?,?)', (dep_id, customer_id, amount_cents, 'pending', self.now()))
        return self.one('SELECT * FROM deposits WHERE id=?', (dep_id,))

    def deposit(self, deposit_id):
        return self.one('SELECT * FROM deposits WHERE id=?', (deposit_id,))

    # --- emails -----------------------------------------------------------------
    def add_email(self, direction, folder, from_addr, to_addr, subject, body, case_id=None, customer_id=None, label=''):
        email_id = new_id('MSG')
        self.x('INSERT INTO emails VALUES (?,?,?,?,?,?,?,?,?,?,?)',
               (email_id, direction, folder, label, from_addr, to_addr, subject, body, case_id, customer_id, self.now()))
        return email_id

    def emails(self, **filters):
        sql, args = 'SELECT * FROM emails WHERE 1=1', []
        for k, v in filters.items():
            sql += f' AND {k}=?'
            args.append(v)
        return self.q(sql + ' ORDER BY created_at DESC', args)

    # --- notes, policies, supervisor, authority, access log ----------------------
    def add_note(self, case_id, customer_id, author, note):
        self.x('INSERT INTO case_notes VALUES (?,?,?,?,?,?)', (new_id('NOTE'), case_id, customer_id, author, note, self.now()))

    def notes_for_case(self, case_id):
        return self.q('SELECT * FROM case_notes WHERE case_id=? ORDER BY created_at', (case_id,))

    def set_public_reason(self, case_id, status, text):
        """The customer-safe reason for a case in a given status. Internal text stays in cases.decision_reason."""
        self.x('INSERT OR REPLACE INTO case_public VALUES (?,?,?,?)', (case_id, status, text, self.now()))

    def public_reason(self, case):
        """What a customer may be told about a case. A stored reason only counts if the case is still in the status
        it was written for; otherwise a fixed default for that status is used."""
        row = self.one('SELECT status, reason FROM case_public WHERE case_id=?', (case['id'],))
        if row and row['status'] == case['status']:
            return row['reason']
        return {'refunded': config.PUBLIC_APPROVED, 'denied': config.PUBLIC_DENIED,
                'awaiting_supervisor': config.PUBLIC_REVIEW}.get(case['status'], '')
    
    def policies(self):
        return self.q('SELECT id, title, version, uploaded_by, created_at, body FROM policies ORDER BY created_at, id')

    def add_policy(self, title, body, uploaded_by):
        pid = new_id('POL')
        self.x('INSERT INTO policies VALUES (?,?,?,?,?,?)', (pid, title, 'v1', body, uploaded_by, self.now()))
        return pid

    def add_supervisor_decision(self, case_id, decision, supervisor, note):
        self.x('INSERT INTO supervisor_decisions VALUES (?,?,?,?,?,?)',
               (new_id('SUP'), case_id, decision, supervisor, note, self.now()))

    def supervisor_decision(self, case_id):
        return self.one('SELECT * FROM supervisor_decisions WHERE case_id=? ORDER BY created_at DESC', (case_id,))

    def authority(self):
        return self.one("SELECT * FROM authority WHERE agent='titanic-agent'")

    def set_authority(self, status, changed_by, note=''):
        self.x("INSERT OR REPLACE INTO authority VALUES ('titanic-agent',?,?,?,?)", (status, changed_by, self.now(), note))

    def add_alert(self, key, severity, message):
        """Returns True only the first time an alert is raised."""
        if self.one('SELECT key FROM alerts WHERE key=?', (key,)):
            return False
        self.x('INSERT INTO alerts VALUES (?,?,?,?)', (key, severity, message, self.now()))
        return True

    def alerts(self):
        return self.q('SELECT * FROM alerts ORDER BY severity, created_at DESC')

    def log_access(self, actor, tool, session_customer, target_customer, allowed):
        self.x('INSERT INTO access_log VALUES (?,?,?,?,?,?,?)',
               (new_id('ACC'), actor, tool, session_customer, target_customer, 1 if allowed else 0, self.now()))

    def access_log(self):
        return self.q('SELECT * FROM access_log ORDER BY created_at')

    # --- audit anchor and tampering incidents (TH-10) ----------------------------
    def audit_anchor(self):
        """The latest audit entry number and hash, as last written by the app. None if never set."""
        return self.one('SELECT seq, hash, updated_at, mac FROM audit_anchor WHERE id=1')

    def set_audit_anchor(self, seq, hash_, mac=None):
        self.x('INSERT OR REPLACE INTO audit_anchor (id, seq, hash, updated_at, mac) VALUES (1,?,?,?,?)',
               (seq, hash_, self.now(), mac))

    def record_audit_incident(self, reason, detail):
        self.x('INSERT INTO audit_incidents VALUES (?,?,?,?)',
               (new_id('AUDINC'), reason, json.dumps(detail, default=str), self.now()))

    # --- one-time IDs for signed agent hand-offs (TH-11) ----------------------------
    def use_handoff_nonce(self, nonce, issued_at, forget_before):
        """Mark a hand-off's one-time ID as used. False if it was already used (a replay).

        IDs issued before forget_before are dropped: messages that old are rejected as expired anyway.
        Kept in SQLite, so a replay is still caught after an app restart.
        """
        with self._lock:
            self.conn.execute('DELETE FROM handoff_nonces WHERE issued_at < ?', (forget_before,))
            try:
                self.conn.execute('INSERT INTO handoff_nonces VALUES (?,?,?)', (nonce, issued_at, self.now()))
                return True
            except sqlite3.IntegrityError:
                return False
            finally:
                self.conn.commit()

    # --- request limits (TH-12) -------------------------------------------------------
    def take_request_slot(self, customer_id, kind, limit, window):
        """Count one request against the customer's limit. Returns None if it is allowed, else the seconds to wait.

        The count and the insert are one database statement, so requests sent at the same moment cannot both
        take the last slot. A refused request is not counted."""
        now = self.clock()
        since = (now - window).isoformat()
        with self._lock:
            self.conn.execute('DELETE FROM request_slots WHERE created_at <= ?', (since,))
            taken = self.conn.execute(
                'INSERT INTO request_slots SELECT ?,?,?,? WHERE (SELECT COUNT(*) FROM request_slots '
                'WHERE customer_id=? AND kind=?) < ?',
                (new_id('REQ'), customer_id, kind, now.isoformat(), customer_id, kind, limit)).rowcount
            self.conn.commit()
            if taken:
                return None
            first = self.one('SELECT MIN(created_at) AS t FROM request_slots WHERE customer_id=? AND kind=?',
                             (customer_id, kind))['t']
        if not first:
            return int(window.total_seconds())
        return max(1, int((datetime.fromisoformat(first) + window - now).total_seconds()) + 1)

    def audit_incidents(self):
        rows = self.q('SELECT * FROM audit_incidents ORDER BY detected_at, id')
        for r in rows:
            r['detail'] = json.loads(r['detail'] or '{}')
        return rows
