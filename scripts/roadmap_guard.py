"""Validate the public implementation checklist, not original requirement acceptance."""
import hashlib
import json
import re
from pathlib import Path

ROW = re.compile(r'^([0-9]+)\. \[ \] \*\*YAPILACAK\*\* — (\S.*)$')
CANDIDATE = re.compile(r'^\s*(?:[-*]\s+|[0-9]+[.)]\s*)\[')


def validate(content):
    ids = []
    for line in content.splitlines():
        if CANDIDATE.match(line):
            match = ROW.fullmatch(line)
            if not match:
                raise ValueError('invalid or unaccepted checklist entry')
            ids.append(int(match[1]))
    if ids != list(range(1, 101)):
        raise ValueError('expected exactly 1..100 in order')
    return len(ids)


def main():
    root = Path(__file__).resolve().parents[1]
    raw = (root / 'docs/OMEGA_100_STEPS.md').read_bytes()
    count = validate(raw.decode('utf-8'))
    print(json.dumps({'schema': 'omega.public-roadmap-check.v1', 'items': count,
                      'checked_complete': 0, 'sha256': hashlib.sha256(raw).hexdigest(),
                      'structure_valid': True, 'production_accepted': False}))


if __name__ == '__main__':
    main()
