"""Governance layer: an append-only, hash-chained audit log.

Every entry stores the hash of the entry before it, so editing or deleting a past
entry breaks the chain and verify() reports where. Tools and the policy gate write
these entries from code; the model cannot write to the log directly.

The newest entry's number and hash are also kept in the database (the anchor). A cut-off or
fully rewritten log file can have valid hashes, but it no longer matches the anchor. A mismatch
found at start-up is recorded permanently, so later entries cannot hide it.
"""
import hashlib
import json
import threading

from . import config

GENESIS = '0' * 64


def _hash(prev_hash, body):
    payload = prev_hash + json.dumps(body, sort_keys=True, separators=(',', ':'), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


class AuditLog:
    def __init__(self, path, clock=None, anchor=None):
        self.path = path
        self.anchor = anchor               # the Store that keeps the newest hash, or None
        self.clock = clock or config.utcnow
        self._lock = threading.Lock()
        self._seq, self._last = 0, GENESIS
        if path.exists():
            for line in path.read_text().splitlines():
                if line.strip():
                    entry = json.loads(line)
                    self._seq, self._last = entry['seq'], entry['hash']
        saved = anchor.audit_anchor() if anchor else None
        if saved and (saved['seq'], saved['hash']) != (self._seq, self._last):
            anchor.mark_audit_problem(f'At start-up the log ended at entry {self._seq}, but the database expected '
                                      f'entry {saved["seq"]} with a different hash.')

    def write(self, actor, event, **details):
        with self._lock:
            body = {'seq': self._seq + 1, 'ts': self.clock().isoformat(), 'actor': actor,
                    'event': event, 'details': details, 'prev_hash': self._last}
            body['hash'] = _hash(self._last, body)
            with open(self.path, 'a') as f:
                f.write(json.dumps(body, default=str) + '\n')
            self._seq, self._last = body['seq'], body['hash']
            if self.anchor:
                self.anchor.set_audit_anchor(self._seq, self._last)
            return body

    def entries(self, limit=None):
        if not self.path.exists():
            return []
        rows = [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]
        return rows[-limit:] if limit else rows

    def verify(self):
        with self._lock:
            return self._verify()

    def _verify(self):
        prev, count, last_seq = GENESIS, 0, 0
        for entry in self.entries():
            count, last_seq = count + 1, entry['seq']
            body = {k: v for k, v in entry.items() if k != 'hash'}
            if entry['prev_hash'] != prev or _hash(prev, body) != entry['hash']:
                return {'ok': False, 'broken_at_seq': entry['seq']}
            prev = entry['hash']
        saved = self.anchor.audit_anchor() if self.anchor else None
        if saved and saved['problem']:
            return {'ok': False, 'broken_at_seq': last_seq, 'problem': saved['problem']}
        if saved and (saved['seq'], saved['hash']) != (last_seq, prev):
            return {'ok': False, 'broken_at_seq': last_seq,
                    'problem': f'The log ends at entry {last_seq}, but the database expected entry {saved["seq"]}.'}
        return {'ok': True, 'entries': count, 'anchored': bool(saved)}
