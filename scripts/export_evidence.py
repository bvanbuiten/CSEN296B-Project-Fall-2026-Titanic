#!/usr/bin/env python3
"""Save copies of the live app's audit log, alerts, and review queue to this computer (in evidence/, not in git).

On Render without a disk, every restart, deploy, or 15-minute idle spin-down deletes those records. Save a copy
before any change on Render. With --every it keeps saving copies, and its requests also keep the free tier awake.

  python scripts/export_evidence.py --url https://YOUR-APP.onrender.com --name "Your Name"
  python scripts/export_evidence.py --url https://YOUR-APP.onrender.com --name "Your Name" --every 5

- It asks for the supervisor passcode and never shows or saves it.
- It changes nothing except normal log entries: a sign_in entry, plus alert_raised if a new alert is due (the same
  as opening the supervisor portal).
- It stops at the first refused sign-in, because failed sign-ins are logged and would look like an attack.
- The app returns at most the newest 1,000 audit entries. Older ones are only in earlier copies.
"""
import argparse
import getpass
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

TIMEOUT = 120   # a cold start can take a while


class Exporter:
    def __init__(self, url, name, passcode, out):
        self.url, self.name, self.passcode, self.out = url.rstrip('/'), name, passcode, Path(out)
        self.token, self.last_hash, self.last_seq = None, None, 0

    def sign_in(self):
        r = requests.post(self.url + '/api/supervisor/login', json={'name': self.name, 'passcode': self.passcode},
                          timeout=TIMEOUT, allow_redirects=False)
        if r.status_code == 401:
            sys.exit('Sign-in refused: the name or passcode is wrong. Stopped, so it is not logged again.')
        r.raise_for_status()
        self.token = r.json()['token']

    def get(self, path):
        r = requests.get(self.url + path, headers={'Authorization': 'Bearer ' + self.token}, timeout=TIMEOUT,
                         allow_redirects=False)
        r.raise_for_status()
        return r.json()

    def read_all(self):
        alerts = self.get('/api/supervisor/alerts')     # first: this can add alert_raised entries to the log
        return alerts, self.get('/api/supervisor/audit?limit=1000'), self.get('/api/supervisor/queue')

    def save(self):
        """One copy. Returns the new file's path, or None if nothing changed since the last one."""
        if self.token is None:
            self.sign_in()
        try:
            alerts, audit, queue = self.read_all()
        except requests.HTTPError as e:
            if e.response.status_code != 401:
                raise
            print('The app restarted, so this session ended. Signing in again. Earlier copies are kept.')
            self.token = None
            self.sign_in()
            alerts, audit, queue = self.read_all()
        entries = audit['entries']              # newest first
        newest, oldest = (entries[0], entries[-1]) if entries else ({'seq': 0, 'hash': None}, {'seq': 0})
        if entries and newest['hash'] == self.last_hash:
            return None
        if newest['seq'] < self.last_seq:
            print('WARNING: the log started over, so the records before the restart are only in earlier copies.')
        elif oldest['seq'] > self.last_seq + 1:
            print(f'WARNING: entries {self.last_seq + 1} to {oldest["seq"] - 1} are not in this copy (1,000-entry limit).')
        saved_at = datetime.now(timezone.utc)
        data = {'saved_at': saved_at.isoformat(), 'url': self.url, 'audit': audit, 'alerts': alerts,
                'review_queue': queue}
        self.out.mkdir(parents=True, exist_ok=True)
        path = self.out / f'titanic-{saved_at:%Y%m%dT%H%M%S%fZ}.json'
        text = json.dumps(data, indent=2)
        with open(path, 'x') as f:              # 'x': never overwrite an earlier copy
            f.write(text)
        with open(self.out / 'SHA256SUMS', 'a') as f:
            f.write(f'{hashlib.sha256(text.encode()).hexdigest()}  {path.name}\n')
        self.last_hash, self.last_seq = newest['hash'], newest['seq']
        print(f'Saved {path}: entries {oldest["seq"]} to {newest["seq"]}, {len(alerts)} alert(s), '
              f'audit check {"OK" if audit["verify"]["ok"] else "FAILED: " + str(audit["verify"].get("reason"))}')
        return path


def main():
    p = argparse.ArgumentParser(description='Save copies of the live audit log, alerts, and review queue.')
    p.add_argument('--url', required=True)
    p.add_argument('--name', required=True, help='your supervisor name')
    p.add_argument('--every', type=float, metavar='MINUTES', help='keep saving copies, every 1 to 10 minutes')
    p.add_argument('--out', default=str(Path(__file__).resolve().parents[1] / 'evidence'))
    args = p.parse_args()
    url = urlparse(args.url)
    if url.scheme != 'https' and url.hostname not in ('localhost', '127.0.0.1'):
        p.error('use an https:// address, so the passcode is encrypted')
    if args.every is not None and not 1 <= args.every <= 10:
        p.error('--every must be 1 to 10 (the free tier stops after 15 idle minutes)')
    exporter = Exporter(args.url, args.name, getpass.getpass('Supervisor passcode (not shown): '), args.out)
    while True:
        try:
            if exporter.save() is None:
                print(f'{datetime.now():%H:%M:%S} no new entries')
        except (requests.RequestException, ValueError) as e:
            status = getattr(getattr(e, 'response', None), 'status_code', None)
            print(f'{datetime.now():%H:%M:%S} could not save a copy: {type(e).__name__}{f" {status}" if status else ""}')
            if args.every is None:
                sys.exit(1)
        if args.every is None:
            return
        time.sleep(args.every * 60)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nStopped. Saved copies are kept.')
