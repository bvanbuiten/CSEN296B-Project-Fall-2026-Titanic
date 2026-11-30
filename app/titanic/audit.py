"""Governance layer: an append-only, hash-chained audit log.

Every entry stores the hash of the entry before it, so editing or deleting a past
entry breaks the chain and verify() reports where. Tools and the policy gate write
these entries from code; the model cannot write to the log directly.

A hash chain on its own cannot catch two attacks (TH-10): cutting entries off the
end, or rewriting the whole file with fresh hashes. Both leave a chain that is
internally valid. To catch them, every write also saves the latest entry number and
hash (the "anchor") in SQLite. At startup the log is compared with the anchor, and
any mismatch is recorded as an incident in SQLite. Incidents are never cleared, so a
mismatch stays recorded even after new entries are added to the log.

The anchor is signed with a key (HMAC) that comes from the TITANIC_AUDIT_KEY setting, not
from the data folder. Someone who can edit both the log and the database still cannot write
an anchor that matches a rewritten log. A missing anchor next to a non-empty log is also
treated as tampering, not trusted.
"""
import hashlib
import hmac
import json
import threading

from . import config

GENESIS = '0' * 64


def _hash(prev_hash, body):
    payload = prev_hash + json.dumps(body, sort_keys=True, separators=(',', ':'), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


class AuditLog:
    def __init__(self, path, clock=None, anchor=None, key=None):
        """anchor: the Store that keeps the latest seq and hash. None means chain-only checks.
        key: signs the anchor; defaults to config.audit_key()."""
        self.path = path
        self.key = key or config.audit_key()
        self.clock = clock or config.utcnow
        self.anchor = anchor
        self._lock = threading.Lock()
        self._seq, self._last = 0, GENESIS
        if path.exists():
            for line in path.read_text().splitlines():
                if line.strip():
                    entry = json.loads(line)
                    self._seq, self._last = entry['seq'], entry['hash']
        self.startup_check = self._check_anchor_at_startup() if anchor is not None else None

    # --- writing ----------------------------------------------------------------
    def write(self, actor, event, **details):
        with self._lock:
            body = {'seq': self._seq + 1, 'ts': self.clock().isoformat(), 'actor': actor,
                    'event': event, 'details': details, 'prev_hash': self._last}
            body['hash'] = _hash(self._last, body)
            with open(self.path, 'a') as f:
                f.write(json.dumps(body, default=str) + '\n')
            self._seq, self._last = body['seq'], body['hash']
            if self.anchor is not None:
                self._save_anchor()
            return body

    # --- the signed anchor ------------------------------------------------------
    def _anchor_mac(self, seq, hash_):
        return hmac.new(self.key, f'{seq}:{hash_}'.encode(), hashlib.sha256).hexdigest()

    def _save_anchor(self):
        self.anchor.set_audit_anchor(self._seq, self._last, self._anchor_mac(self._seq, self._last))

    def _anchor_trust_problem(self, anchor, file_seq):
        """An anchor can only be trusted if it exists once the log has entries, and carries a valid signature."""
        if anchor is None:
            return {'reason': 'anchor_missing', 'file_seq': file_seq} if file_seq > 0 else None
        if not anchor.get('mac'):
            return {'reason': 'anchor_not_signed', 'file_seq': file_seq, 'anchor_seq': anchor['seq']}
        if not hmac.compare_digest(anchor['mac'], self._anchor_mac(anchor['seq'], anchor['hash'])):
            return {'reason': 'anchor_forged', 'file_seq': file_seq, 'anchor_seq': anchor['seq']}
        return None

    # --- reading ----------------------------------------------------------------
    def entries(self, limit=None):
        if not self.path.exists():
            return []
        rows = [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]
        return rows[-limit:] if limit else rows

    def _file_tail(self):
        """(seq, hash) of the last entry actually in the file, read fresh from disk."""
        rows = self.entries()
        return (rows[-1]['seq'], rows[-1]['hash']) if rows else (0, GENESIS)

    # --- checking ---------------------------------------------------------------
    def verify_chain(self):
        """Hash chain only. Catches edits and deletions in the middle, not cut-offs or full rewrites."""
        prev = GENESIS
        count = 0
        for entry in self.entries():
            body = {k: v for k, v in entry.items() if k != 'hash'}
            if entry['prev_hash'] != prev or _hash(prev, body) != entry['hash']:
                return {'ok': False, 'reason': 'chain_broken', 'broken_at_seq': entry['seq']}
            prev = entry['hash']
            count += 1
        return {'ok': True, 'entries': count}

    def _compare_with_anchor(self):
        """Compare the file's last entry with the anchor in SQLite. Returns a problem dict or None."""
        anchor = self.anchor.audit_anchor()
        file_seq, file_hash = self._file_tail()
        trust = self._anchor_trust_problem(anchor, file_seq)
        if trust:
            return trust
        if anchor is None:
            return None
        if file_seq < anchor['seq']:
            return {'reason': 'truncated', 'file_seq': file_seq, 'anchor_seq': anchor['seq']}
        if file_seq > anchor['seq']:
            return {'reason': 'unexpected_entries', 'file_seq': file_seq, 'anchor_seq': anchor['seq']}
        if file_hash != anchor['hash']:
            return {'reason': 'rewritten', 'file_seq': file_seq, 'anchor_seq': anchor['seq']}
        return None

    def _check_anchor_at_startup(self):
        chain = self.verify_chain()
        problems = []
        if not chain['ok']:
            problems.append({'reason': 'chain_broken', 'broken_at_seq': chain['broken_at_seq']})
        mismatch = self._compare_with_anchor()
        if mismatch:
            problems.append(mismatch)
        for p in problems:
            self.anchor.record_audit_incident(p['reason'], p)
        if problems:
            # Re-anchor on the log as it is now, so the next tampering is caught too.
            # The incidents above stay in SQLite for good.
            self._save_anchor()
            self.write('system', 'audit_tamper_detected', problems=problems)
        return {'ok': not problems, 'problems': problems}

    def verify(self):
        """Full check: hash chain, the live anchor comparison, and every recorded incident."""
        chain = self.verify_chain()
        if self.anchor is None:
            return chain
        result = dict(chain)
        incidents = self.anchor.audit_incidents()
        result['incidents'] = incidents
        if chain['ok']:
            with self._lock:  # so a write in progress is not mistaken for a mismatch
                mismatch = self._compare_with_anchor()
            if mismatch:
                result.update(ok=False, **mismatch)
        if incidents and 'reason' not in result:
            # Nothing wrong right now, but tampering was caught earlier: report the latest one.
            result.update(incidents[-1]['detail'])
        if incidents:
            result['ok'] = False
        return result
