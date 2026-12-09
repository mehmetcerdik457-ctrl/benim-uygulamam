"""Offline verification of signed deployment evidence; never deploys or admits production."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from urllib.parse import quote

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

FIELDS = ('source_commit', 'artifact_sha256', 'rollback_sha256', 'acceptance_sha256',
          'target', 'deployment_id', 'scope', 'purpose', 'challenge', 'challenge_expires_at')
STAGES = ('build', 'deploy', 'smoke', 'rollback')
BUNDLE_FILES = {'artifact': 'artifact_sha256', 'rollback': 'rollback_sha256', 'acceptance': 'acceptance_sha256'}
REGISTRY_TABLE = 'deployment_challenges_v1'
REGISTRY_COLUMNS = {
    'challenge', 'scope', 'purpose', 'source_commit', 'artifact_sha256', 'rollback_sha256',
    'acceptance_sha256', 'target', 'deployment_id', 'issued_at', 'expires_at',
    'state', 'consumed_at', 'receipt_sha256',
}


def match(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def bounded_read(path, limit):
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('oversized input')
    return data


def file_hash(root, rel, max_bytes=None):
    if not isinstance(rel, str) or len(rel) > 240 or '\\' in rel or ':' in rel:
        raise ValueError('invalid evidence path')
    parts = rel.split('/')
    if any(x in ('', '.', '..') for x in parts):
        raise ValueError('invalid evidence path')
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(root, flags | os.O_DIRECTORY)
    try:
        for index, part in enumerate(parts):
            child = os.open(part, flags | (os.O_DIRECTORY if index < len(parts)-1 else 0), dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size == 0
                or (max_bytes is not None and info.st_size > max_bytes)):
            raise ValueError('invalid evidence file')
        digest = hashlib.sha256()
        size = 0
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                size += len(block)
                if size > info.st_size:
                    raise ValueError('evidence changed during verification')
                digest.update(block)
        final = os.fstat(fd)
        if size != info.st_size or final.st_mtime_ns != info.st_mtime_ns or final.st_ctime_ns != info.st_ctime_ns:
            raise ValueError('evidence changed during verification')
        return digest.hexdigest()
    finally:
        os.close(fd)


def log_hash(root, rel):
    return file_hash(root, rel, max_bytes=25 * 1024 * 1024)


def _trusted_keys(auditor_key, owner_key, execution_key):
    keys = [load_pem_public_key(bounded_read(Path(p), 16384))
            for p in (auditor_key, owner_key, execution_key)]
    if any(not isinstance(key, Ed25519PublicKey) for key in keys):
        raise ValueError('three independent Ed25519 keys required')
    if len({key.public_bytes_raw() for key in keys}) != 3:
        raise ValueError('auditor, owner, and execution keys must be independent')
    return keys


def _verify_signed(receipt, root, auditor_key, owner_key, execution_key, expected):
    """Verify signed data only; callers consume a challenge after all other checks pass."""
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
        if not match(expected['scope'], r'[A-Za-z0-9][A-Za-z0-9._:/#-]{0,239}'):
            raise ValueError('invalid trusted scope')
        if expected['purpose'] not in ('AUDIT', 'REPRODUCE'):
            raise ValueError('invalid challenge purpose')
        expiry = expected['challenge_expires_at']
        if type(expiry) is not int or expiry <= 0 or int(time.time()) > expiry:
            raise ValueError('challenge expired or invalid')
        if expected['artifact_sha256'] == expected['rollback_sha256']:
            raise ValueError('rollback must identify a distinct artifact')
        envelope_fields = {'payload', 'auditor_signature', 'owner_signature', 'execution_signature'}
        if set(receipt) != envelope_fields:
            raise ValueError('invalid envelope')
        payload = receipt['payload']
        if set(payload) != set(FIELDS) | {'schema', 'stages'} or payload['schema'] != 'omega.deployment-attestation.v2':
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
        keys = _trusted_keys(auditor_key, owner_key, execution_key)
        for key, field in zip(keys[:2], ('auditor_signature', 'owner_signature')):
            signature = receipt[field]
            if not isinstance(signature, str) or len(signature) != 88:
                raise ValueError('invalid signature encoding')
            key.verify(base64.b64decode(signature, validate=True), message)
        execution_message = json.dumps(
            {'schema': 'omega.release-execution-attestation.v1', 'payload': payload},
            sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
        execution_signature = receipt['execution_signature']
        if not isinstance(execution_signature, str) or len(execution_signature) != 88:
            raise ValueError('invalid execution signature encoding')
        keys[2].verify(base64.b64decode(execution_signature, validate=True), execution_message)
        for stage in stages:
            if log_hash(root, stage['log_path']) != stage['log_sha256']:
                raise ValueError('log integrity mismatch')
    except Exception:
        return {'attestation_verified': False, 'production_accepted': False}
    return {'attestation_verified': True, 'production_accepted': False}


def _registry_path(path):
    p = Path(path)
    if not p.is_absolute() or '..' in p.parts:
        raise ValueError('challenge registry path must be absolute')
    current = Path(p.anchor)
    for part in p.parts[1:-1]:
        current = current / part
        info = current.lstat()
        shared_tmp = bool(info.st_mode & stat.S_ISVTX) and info.st_uid == 0
        if (stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode)
                or (info.st_mode & 0o022 and not shared_tmp)):
            raise ValueError('unsafe challenge registry directory')
    info = p.lstat()
    if (stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_size == 0):
        raise ValueError('unsafe or missing challenge registry')
    return p


def _consume_challenge(registry_path, expected, receipt):
    """Atomically consume an issued nonce. Consumed rows are retained permanently."""
    p = _registry_path(registry_path)
    uri = 'file:' + quote(str(p), safe='/') + '?mode=rw'
    db = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
    try:
        db.execute('PRAGMA busy_timeout=5000')
        db.execute('PRAGMA synchronous=FULL')
        columns = {row[1] for row in db.execute(f'PRAGMA table_info({REGISTRY_TABLE})')}
        if columns != REGISTRY_COLUMNS:
            raise ValueError('untrusted challenge registry schema')
        objects = db.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if objects != [('table', REGISTRY_TABLE)]:
            raise ValueError('unexpected challenge registry objects')
        db.execute('BEGIN IMMEDIATE')
        row = db.execute(
            f'''SELECT scope, purpose, source_commit, artifact_sha256, rollback_sha256, acceptance_sha256,
                       target, deployment_id, issued_at, expires_at, state
                FROM {REGISTRY_TABLE} WHERE challenge = ?''',
            (expected['challenge'],),
        ).fetchone()
        if row is None:
            raise ValueError('challenge was not issued by trusted registry')
        scope, purpose, source, artifact, rollback, acceptance, target, deployment_id, issued_at, expires_at, state = row
        now = int(time.time())
        bound = (scope, purpose, source, artifact, rollback, acceptance, target, deployment_id, expires_at)
        wanted = tuple(expected[name] for name in (
            'scope', 'purpose', 'source_commit', 'artifact_sha256', 'rollback_sha256',
            'acceptance_sha256', 'target', 'deployment_id', 'challenge_expires_at'))
        if bound != wanted or type(issued_at) is not int or issued_at > now or now > expires_at or state != 'ISSUED':
            raise ValueError('challenge is mismatched, expired, or already consumed')
        receipt_digest = hashlib.sha256(json.dumps(
            receipt, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')).hexdigest()
        cursor = db.execute(
            f'''UPDATE {REGISTRY_TABLE}
                SET state = 'CONSUMED', consumed_at = ?, receipt_sha256 = ?
                WHERE challenge = ? AND state = 'ISSUED' ''',
            (now, receipt_digest, expected['challenge']),
        )
        if cursor.rowcount != 1:
            raise ValueError('challenge consumption race denied')
        db.execute('COMMIT')
    except Exception:
        if db.in_transaction:
            db.execute('ROLLBACK')
        raise
    finally:
        db.close()


def verify(receipt, root, auditor_key, owner_key, execution_key, expected, challenge_registry):
    """Verify and consume a challenge once; the function never executes deployment steps."""
    verdict = _verify_signed(receipt, root, auditor_key, owner_key, execution_key, expected)
    if not verdict['attestation_verified']:
        return verdict
    try:
        _consume_challenge(challenge_registry, expected, receipt)
    except Exception:
        return {'attestation_verified': False, 'production_accepted': False}
    return verdict


def verify_bundle(receipt, root, auditor_key, owner_key, execution_key, expected, paths, challenge_registry):
    """Bind files, verify independent signatures, then atomically consume the challenge."""
    verdict = {**_verify_signed(receipt, root, auditor_key, owner_key, execution_key, expected),
               'bundle_files_verified': False}
    if not verdict['attestation_verified']:
        return verdict
    try:
        if not isinstance(paths, dict) or set(paths) != set(BUNDLE_FILES):
            raise ValueError('missing or unexpected bundle paths')
        bundle_paths = set(paths.values())
        stage_paths = {stage['log_path'] for stage in receipt['payload']['stages']}
        if len(bundle_paths) != len(BUNDLE_FILES) or bundle_paths & stage_paths:
            raise ValueError('bundle and stage evidence must use separate files')
        for role, field in BUNDLE_FILES.items():
            if file_hash(root, paths[role]) != expected[field]:
                raise ValueError('bundle digest mismatch')
    except (OSError, sqlite3.Error, TypeError, ValueError):
        return verdict
    try:
        _consume_challenge(challenge_registry, expected, receipt)
    except Exception:
        return {'attestation_verified': False, 'bundle_files_verified': False, 'production_accepted': False}
    return {**verdict, 'bundle_files_verified': True}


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
    for name in ('receipt', 'expected', 'root', 'auditor-key', 'owner-key', 'execution-key', 'challenge-registry'):
        p.add_argument('--'+name, type=Path, required=True)
    p.add_argument('--bundle-paths', type=Path, help='Operator-selected JSON paths for candidate, rollback and acceptance files')
    args = p.parse_args()
    bundle_mode = args.bundle_paths is not None
    try:
        inputs = (read_json(args.receipt), args.root, args.auditor_key, args.owner_key,
                  args.execution_key, read_json(args.expected))
        if bundle_mode:
            result = verify_bundle(*inputs, read_json(args.bundle_paths), args.challenge_registry)
        else:
            result = verify(*inputs, args.challenge_registry)
    except Exception:
        result = {'attestation_verified': False, 'production_accepted': False}
        if bundle_mode:
            result['bundle_files_verified'] = False
    print(json.dumps(result, sort_keys=True))
    verified = result['bundle_files_verified'] if bundle_mode else result['attestation_verified']
    return 0 if verified else 1


if __name__ == '__main__':
    raise SystemExit(main())
