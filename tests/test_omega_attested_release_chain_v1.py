import base64
import hashlib
import importlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def public_pem(key):
    return key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)


def registry_path(root):
    return root / 'challenge-registry.sqlite'


def create_registry(root, expected):
    path = registry_path(root)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    os.close(fd)
    with sqlite3.connect(path) as db:
        db.execute('''CREATE TABLE deployment_challenges_v1 (
            challenge TEXT PRIMARY KEY,
            scope TEXT NOT NULL,
            purpose TEXT NOT NULL CHECK(purpose IN ('AUDIT','REPRODUCE')),
            source_commit TEXT NOT NULL,
            artifact_sha256 TEXT NOT NULL,
            rollback_sha256 TEXT NOT NULL,
            acceptance_sha256 TEXT NOT NULL,
            target TEXT NOT NULL,
            deployment_id TEXT NOT NULL,
            issued_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('ISSUED','CONSUMED','REVOKED')),
            consumed_at INTEGER,
            receipt_sha256 TEXT
        )''')
        db.execute('''INSERT INTO deployment_challenges_v1
            (challenge,scope,purpose,source_commit,artifact_sha256,rollback_sha256,acceptance_sha256,
             target,deployment_id,issued_at,expires_at,state)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
            (expected['challenge'], expected['scope'], expected['purpose'], expected['source_commit'],
             expected['artifact_sha256'], expected['rollback_sha256'],
             expected['acceptance_sha256'], expected['target'], expected['deployment_id'],
             int(time.time()) - 1, expected['challenge_expires_at'], 'ISSUED'))
    return path


def fixture(root):
    keys = [Ed25519PrivateKey.generate() for _ in range(3)]
    for name, key in zip(('auditor.pem', 'owner.pem', 'execution.pem'), keys):
        (root / name).write_bytes(public_pem(key))
    expected = dict(source_commit='a'*40, artifact_sha256='b'*64, rollback_sha256='c'*64,
                    acceptance_sha256='d'*64, target='isolated-staging', deployment_id='deploy-001',
                    scope='mehmetcerdik457-ctrl/benim-uygulamam#164', purpose='AUDIT', challenge='e'*64,
                    challenge_expires_at=int(time.time()) + 3600)
    stages = []
    for name in ('build', 'deploy', 'smoke', 'rollback'):
        path = name + '.log'
        data = ('synthetic ' + name).encode()
        (root / path).write_bytes(data)
        stages.append(dict(stage=name, result='PASS', log_path=path, log_sha256=digest(data)))
    payload = dict(schema='omega.deployment-attestation.v2', **expected, stages=stages)
    create_registry(root, expected)
    return keys, expected, payload


def sign(payload, keys):
    msg = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
    execution_msg = json.dumps(
        {'schema': 'omega.release-execution-attestation.v1', 'payload': payload},
        sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
    return dict(payload=payload,
                auditor_signature=base64.b64encode(keys[0].sign(msg)).decode(),
                owner_signature=base64.b64encode(keys[1].sign(msg)).decode(),
                execution_signature=base64.b64encode(keys[2].sign(execution_msg)).decode())


def verify(root, receipt, expected, same_key=False, same_execution_key=False, registry=None):
    module = importlib.import_module('scripts.omega_attested_release_chain_v1')
    return module.verify(
        receipt, root, root/'auditor.pem', root/('auditor.pem' if same_key else 'owner.pem'),
        root/('auditor.pem' if same_execution_key else 'execution.pem'), expected,
        registry or registry_path(root))


def test_valid_three_signed_receipt_is_consumed_once(tmp_path):
    keys, expected, payload = fixture(tmp_path)
    receipt = sign(payload, keys)
    assert verify(tmp_path, receipt, expected) == {'attestation_verified': True, 'production_accepted': False}
    assert verify(tmp_path, receipt, expected) == {'attestation_verified': False, 'production_accepted': False}
    with sqlite3.connect(registry_path(tmp_path)) as db:
        row = db.execute('SELECT state, consumed_at, receipt_sha256 FROM deployment_challenges_v1').fetchone()
    assert row[0] == 'CONSUMED'
    assert isinstance(row[1], int) and row[2] == digest(json.dumps(receipt, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode())


@pytest.mark.parametrize('case', ['wrong_source', 'wrong_artifact', 'wrong_target', 'wrong_challenge',
                                  'wrong_acceptance', 'wrong_deployment', 'wrong_rollback', 'failed_smoke',
                                  'missing_stage', 'reorder', 'tampered_log', 'tampered_signature',
                                  'same_key', 'same_execution_key', 'traversal', 'duplicate_log',
                                  'same_artifact', 'extra_field'])
def test_invalid_receipt_denied(tmp_path, case):
    keys, expected, payload = fixture(tmp_path)
    if case.startswith('wrong_'):
        field = {'source':'source_commit','artifact':'artifact_sha256','target':'target','challenge':'challenge',
                 'acceptance':'acceptance_sha256','deployment':'deployment_id','rollback':'rollback_sha256'}[case[6:]]
        payload[field] = 'f'*len(payload[field])
    elif case == 'failed_smoke': payload['stages'][2]['result'] = 'FAIL'
    elif case == 'missing_stage': payload['stages'].pop()
    elif case == 'reorder': payload['stages'].reverse()
    elif case == 'tampered_log': (tmp_path/'build.log').write_text('changed')
    elif case == 'traversal': payload['stages'][0]['log_path'] = '../build.log'
    elif case == 'duplicate_log': payload['stages'][1].update(log_path='build.log', log_sha256=payload['stages'][0]['log_sha256'])
    elif case == 'same_artifact': expected['rollback_sha256'] = payload['rollback_sha256'] = expected['artifact_sha256']
    elif case == 'extra_field': payload['unexpected'] = True
    receipt = sign(payload, keys)
    if case == 'tampered_signature': receipt['owner_signature'] = base64.b64encode(b'0'*64).decode()
    assert verify(tmp_path, receipt, expected, same_key=case=='same_key',
                  same_execution_key=case=='same_execution_key')['attestation_verified'] is False
    with sqlite3.connect(registry_path(tmp_path)) as db:
        assert db.execute('SELECT state FROM deployment_challenges_v1').fetchone()[0] == 'ISSUED'


def test_symlink_log_denied(tmp_path):
    keys, expected, payload = fixture(tmp_path)
    (tmp_path/'build.log').rename(tmp_path/'actual.log')
    (tmp_path/'build.log').symlink_to('actual.log')
    assert not verify(tmp_path, sign(payload, keys), expected)['attestation_verified']


def test_missing_trusted_context_denied(tmp_path):
    keys, expected, payload = fixture(tmp_path)
    del expected['challenge']
    assert not verify(tmp_path, sign(payload, keys), expected)['attestation_verified']


def test_expired_challenge_denied_and_not_consumed(tmp_path):
    keys, expected, payload = fixture(tmp_path)
    expected['challenge_expires_at'] = int(time.time()) - 1
    payload.update(expected)
    assert not verify(tmp_path, sign(payload, keys), expected)['attestation_verified']
    with sqlite3.connect(registry_path(tmp_path)) as db:
        assert db.execute('SELECT state FROM deployment_challenges_v1').fetchone()[0] == 'ISSUED'


def test_audit_and_reproduction_challenges_cannot_be_reused_across_purposes(tmp_path):
    keys, expected, payload = fixture(tmp_path)
    expected['purpose'] = payload['purpose'] = 'REPRODUCE'
    result = verify(tmp_path, sign(payload, keys), expected)
    assert result == {'attestation_verified': False, 'production_accepted': False}
    with sqlite3.connect(registry_path(tmp_path)) as db:
        assert db.execute('SELECT state FROM deployment_challenges_v1').fetchone()[0] == 'ISSUED'


def test_missing_or_symlink_registry_denied(tmp_path):
    keys, expected, payload = fixture(tmp_path)
    receipt = sign(payload, keys)
    assert not verify(tmp_path, receipt, expected, registry=tmp_path/'missing.sqlite')['attestation_verified']
    alias = tmp_path/'alias.sqlite'
    alias.symlink_to(registry_path(tmp_path))
    assert not verify(tmp_path, receipt, expected, registry=alias)['attestation_verified']


def bundle_fixture(root, *, reuse_build_log=False):
    keys, expected, payload = fixture(root)
    paths = {}
    for role in ('artifact', 'rollback', 'acceptance'):
        data = f'synthetic {role} file'.encode()
        paths[role] = f'{role}.bin'
        (root / paths[role]).write_bytes(data)
        expected[f'{role}_sha256'] = digest(data)
    if reuse_build_log:
        paths['artifact'] = 'build.log'
        expected['artifact_sha256'] = digest((root / 'build.log').read_bytes())
    payload.update(expected)
    with sqlite3.connect(registry_path(root)) as db:
        db.execute('''UPDATE deployment_challenges_v1 SET artifact_sha256=?, rollback_sha256=?, acceptance_sha256=?
                      WHERE challenge=?''', (expected['artifact_sha256'], expected['rollback_sha256'],
                                              expected['acceptance_sha256'], expected['challenge']))
    return sign(payload, keys), expected, paths


def verify_bundle_fixture(root, receipt, expected, paths, *, same_execution_key=False):
    module = importlib.import_module('scripts.omega_attested_release_chain_v1')
    return module.verify_bundle(receipt, root, root/'auditor.pem', root/'owner.pem',
                                root/('auditor.pem' if same_execution_key else 'execution.pem'),
                                expected, paths, registry_path(root))


def test_release_bundle_binds_actual_files_and_consumes_challenge(tmp_path):
    receipt, expected, paths = bundle_fixture(tmp_path)
    result = verify_bundle_fixture(tmp_path, receipt, expected, paths)
    assert result == {'attestation_verified': True, 'bundle_files_verified': True, 'production_accepted': False}
    replay = verify_bundle_fixture(tmp_path, receipt, expected, paths)
    assert replay == {'attestation_verified': False, 'bundle_files_verified': False, 'production_accepted': False}


@pytest.mark.parametrize('role', ['artifact', 'rollback', 'acceptance'])
def test_release_bundle_rejects_replaced_file_without_consuming_challenge(tmp_path, role):
    receipt, expected, paths = bundle_fixture(tmp_path)
    (tmp_path / paths[role]).write_bytes(b'replaced fixture')
    result = verify_bundle_fixture(tmp_path, receipt, expected, paths)
    assert result == {'attestation_verified': True, 'bundle_files_verified': False, 'production_accepted': False}
    with sqlite3.connect(registry_path(tmp_path)) as db:
        assert db.execute('SELECT state FROM deployment_challenges_v1').fetchone()[0] == 'ISSUED'


@pytest.mark.parametrize('case', ['symlink', 'hardlink', 'missing_role'])
def test_release_bundle_rejects_ambiguous_or_incomplete_paths(tmp_path, case):
    receipt, expected, paths = bundle_fixture(tmp_path)
    if case == 'symlink':
        (tmp_path / 'link').symlink_to(tmp_path / paths['artifact'])
        paths['artifact'] = 'link'
    elif case == 'hardlink':
        (tmp_path / 'link').hardlink_to(tmp_path / paths['artifact'])
        paths['artifact'] = 'link'
    else:
        del paths['rollback']
    result = verify_bundle_fixture(tmp_path, receipt, expected, paths)
    assert not result['bundle_files_verified']
    assert not result['production_accepted']


def test_release_bundle_rejects_stage_log_reuse_even_with_matching_digest(tmp_path):
    receipt, expected, paths = bundle_fixture(tmp_path, reuse_build_log=True)
    result = verify_bundle_fixture(tmp_path, receipt, expected, paths)
    assert result == {'attestation_verified': True, 'bundle_files_verified': False, 'production_accepted': False}


def _cli_common(tmp_path):
    return [sys.executable, '-m', 'scripts.omega_attested_release_chain_v1',
            '--root', str(tmp_path), '--receipt', str(tmp_path/'receipt.json'),
            '--expected', str(tmp_path/'expected.json'), '--owner-key', str(tmp_path/'owner.pem'),
            '--auditor-key', str(tmp_path/'auditor.pem'), '--execution-key', str(tmp_path/'execution.pem'),
            '--challenge-registry', str(registry_path(tmp_path))]


def test_release_chain_cli_receipt_only_consumes_challenge(tmp_path):
    keys, expected, payload = fixture(tmp_path)
    (tmp_path/'receipt.json').write_text(json.dumps(sign(payload, keys)), encoding='utf-8')
    (tmp_path/'expected.json').write_text(json.dumps(expected), encoding='utf-8')
    common = _cli_common(tmp_path)
    verified = subprocess.run(common, capture_output=True, text=True, check=True, timeout=15)
    assert json.loads(verified.stdout) == {'attestation_verified': True, 'production_accepted': False}
    replayed = subprocess.run(common, capture_output=True, text=True, timeout=15)
    assert replayed.returncode == 1
    assert json.loads(replayed.stdout) == {'attestation_verified': False, 'production_accepted': False}


def test_release_bundle_cli_fails_closed_on_artifact_mismatch(tmp_path):
    receipt, expected, paths = bundle_fixture(tmp_path)
    correct = (tmp_path / paths['artifact']).read_bytes()
    for name, data in [('receipt', receipt), ('expected', expected), ('bundle-paths', paths)]:
        (tmp_path / f'{name}.json').write_text(json.dumps(data), encoding='utf-8')
    (tmp_path / paths['artifact']).write_bytes(b'replaced fixture')
    common = _cli_common(tmp_path) + ['--bundle-paths', str(tmp_path/'bundle-paths.json')]
    denied = subprocess.run(common, capture_output=True, text=True, timeout=15)
    assert denied.returncode == 1
    assert json.loads(denied.stdout) == {
        'attestation_verified': True, 'bundle_files_verified': False, 'production_accepted': False,
    }
    with sqlite3.connect(registry_path(tmp_path)) as db:
        assert db.execute('SELECT state FROM deployment_challenges_v1').fetchone()[0] == 'ISSUED'
    (tmp_path / paths['artifact']).write_bytes(correct)
    verified = subprocess.run(common, capture_output=True, text=True, check=True, timeout=15)
    assert json.loads(verified.stdout)['bundle_files_verified'] is True


def test_release_bundle_cli_consumes_challenge_and_denies_replay(tmp_path):
    receipt, expected, paths = bundle_fixture(tmp_path)
    for name, data in [('receipt', receipt), ('expected', expected), ('bundle-paths', paths)]:
        (tmp_path / f'{name}.json').write_text(json.dumps(data), encoding='utf-8')
    common = _cli_common(tmp_path)
    verified = subprocess.run(common + ['--bundle-paths', str(tmp_path/'bundle-paths.json')],
                               capture_output=True, text=True, check=True, timeout=15)
    assert json.loads(verified.stdout)['bundle_files_verified']
    replayed = subprocess.run(common + ['--bundle-paths', str(tmp_path/'bundle-paths.json')],
                              capture_output=True, text=True, timeout=15)
    assert replayed.returncode == 1
    assert json.loads(replayed.stdout) == {
        'attestation_verified': False, 'bundle_files_verified': False, 'production_accepted': False,
    }


def test_concurrent_consumers_accept_exactly_one(tmp_path):
    receipt, expected, paths = bundle_fixture(tmp_path)
    for name, data in [('receipt', receipt), ('expected', expected), ('bundle-paths', paths)]:
        (tmp_path / f'{name}.json').write_text(json.dumps(data), encoding='utf-8')
    command = _cli_common(tmp_path) + ['--bundle-paths', str(tmp_path/'bundle-paths.json')]
    first = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    second = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    one_out, one_err = first.communicate(timeout=20)
    two_out, two_err = second.communicate(timeout=20)
    assert first.returncode in (0, 1), one_err
    assert second.returncode in (0, 1), two_err
    assert sorted([first.returncode, second.returncode]) == [0, 1]
    results = [json.loads(one_out), json.loads(two_out)]
    assert sum(result['bundle_files_verified'] for result in results) == 1
    with sqlite3.connect(registry_path(tmp_path)) as db:
        assert db.execute('SELECT state FROM deployment_challenges_v1').fetchone()[0] == 'CONSUMED'


def test_verifier_never_authorizes_production_or_executes_deployment(tmp_path):
    receipt, expected, paths = bundle_fixture(tmp_path)
    result = verify_bundle_fixture(tmp_path, receipt, expected, paths)
    assert result['production_accepted'] is False
    assert set(result) == {'attestation_verified', 'bundle_files_verified', 'production_accepted'}
