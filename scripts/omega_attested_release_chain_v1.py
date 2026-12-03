"""Offline verification of signed deployment evidence; never deploys or admits production."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

FIELDS = ('source_commit', 'artifact_sha256', 'rollback_sha256', 'acceptance_sha256', 'target', 'deployment_id', 'challenge')
STAGES = ('build', 'deploy', 'smoke', 'rollback')


def match(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def bounded_read(path, limit):
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('oversized input')
    return data


def log_hash(root, rel):
    if not isinstance(rel, str) or len(rel) > 240 or '\\' in rel or ':' in rel:
        raise ValueError('invalid log path')
    parts = rel.split('/')
    if any(x in ('', '.', '..') for x in parts):
        raise ValueError('invalid log path')
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(root, flags | os.O_DIRECTORY)
    try:
        for index, part in enumerate(parts):
            child = os.open(part, flags | (os.O_DIRECTORY if index < len(parts)-1 else 0), dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 25*1024*1024:
            raise ValueError('invalid log file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            data = stream.read(25*1024*1024 + 1)
        if not data or len(data) > 25*1024*1024:
            raise ValueError('invalid log size')
        return hashlib.sha256(data).hexdigest()
    finally:
        os.close(fd)


def verify(receipt, root, auditor_key, owner_key, expected):
    """Expected values and trust keys must come from independent operator context."""
    try:
        if set(expected) != set(FIELDS):
            raise ValueError('missing trusted context')
        if not match(expected['source_commit'], r'[0-9a-f]{40}'):
            raise ValueError('invalid source')
        for field in ('artifact_sha256', 'rollback_sha256', 'acceptance_sha256', 'challenge'):
            if not match(expected[field], r'[0-9a-f]{64}'):
                raise ValueError('invalid digest or challenge')
        for field in ('target', 'deployment_id'):
            if not match(expected[field], r'[A-Za-z0-9][A-Za-z0-9._/-]{0,119}'):
                raise ValueError('invalid target or deployment identity')
        if expected['artifact_sha256'] == expected['rollback_sha256']:
            raise ValueError('rollback must identify a distinct artifact')
        if set(receipt) != {'payload', 'auditor_signature', 'owner_signature'}:
            raise ValueError('invalid envelope')
        payload = receipt['payload']
        if set(payload) != set(FIELDS) | {'schema', 'stages'} or payload['schema'] != 'omega.deployment-attestation.v1':
            raise ValueError('invalid payload')
        if any(payload[field] != expected[field] for field in FIELDS):
            raise ValueError('trusted context mismatch')
        stages = payload['stages']
        if not isinstance(stages, list) or len(stages) != len(STAGES):
            raise ValueError('missing stages')
        paths = set()
        for name, stage in zip(STAGES, stages):
            if set(stage) != {'stage', 'result', 'log_path', 'log_sha256'} or stage['stage'] != name or stage['result'] != 'PASS':
                raise ValueError('invalid or failed stage')
            if not match(stage['log_sha256'], r'[0-9a-f]{64}') or not isinstance(stage['log_path'], str) or stage['log_path'] in paths:
                raise ValueError('invalid or duplicate log')
            paths.add(stage['log_path'])
        message = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
        keys = [load_pem_public_key(bounded_read(Path(p), 16384)) for p in (auditor_key, owner_key)]
        if any(not isinstance(k, Ed25519PublicKey) for k in keys) or keys[0].public_bytes_raw() == keys[1].public_bytes_raw():
            raise ValueError('independent Ed25519 keys required')
        for key, field in zip(keys, ('auditor_signature', 'owner_signature')):
            signature = receipt[field]
            if not isinstance(signature, str) or len(signature) != 88:
                raise ValueError('invalid signature encoding')
            key.verify(base64.b64decode(signature, validate=True), message)
        for stage in stages:
            if log_hash(root, stage['log_path']) != stage['log_sha256']:
                raise ValueError('log integrity mismatch')
    except Exception:
        return {'attestation_verified': False, 'production_accepted': False}
    return {'attestation_verified': True, 'production_accepted': False}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON property')
        result[key] = value
    return result


def read_json(path):
    return json.loads(bounded_read(path, 1024*1024), object_pairs_hook=unique)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('receipt', 'expected', 'root', 'auditor-key', 'owner-key'):
        p.add_argument('--'+name, type=Path, required=True)
    args = p.parse_args()
    try:
        result = verify(read_json(args.receipt), args.root, args.auditor_key, args.owner_key, read_json(args.expected))
    except Exception:
        result = {'attestation_verified': False, 'production_accepted': False}
    print(json.dumps(result, sort_keys=True))
    return 0 if result['attestation_verified'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
