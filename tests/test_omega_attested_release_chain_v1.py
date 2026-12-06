import base64
import hashlib
import importlib
import json
import subprocess
import sys

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from scripts.omega_attested_release_chain_v1 import verify_bundle


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fixture(root):
    keys = [Ed25519PrivateKey.generate() for _ in range(2)]
    for name, key in zip(('auditor.pem', 'owner.pem'), keys):
        (root / name).write_bytes(key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
    expected = dict(source_commit='a'*40, artifact_sha256='b'*64, rollback_sha256='c'*64,
                    acceptance_sha256='d'*64, target='isolated-staging', deployment_id='deploy-001', challenge='e'*64)
    stages = []
    for name in ('build', 'deploy', 'smoke', 'rollback'):
        path = name + '.log'
        data = ('synthetic ' + name).encode()
        (root / path).write_bytes(data)
        stages.append(dict(stage=name, result='PASS', log_path=path, log_sha256=digest(data)))
    payload = dict(schema='omega.deployment-attestation.v1', **expected, stages=stages)
    return keys, expected, payload


def sign(payload, keys):
    msg = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
    return dict(payload=payload, auditor_signature=base64.b64encode(keys[0].sign(msg)).decode(),
                owner_signature=base64.b64encode(keys[1].sign(msg)).decode())


def verify(root, receipt, expected, same_key=False):
    module = importlib.import_module('scripts.omega_attested_release_chain_v1')
    return module.verify(receipt, root, root/'auditor.pem', root/('auditor.pem' if same_key else 'owner.pem'), expected)


def test_valid_dual_signed_receipt(tmp_path):
    keys, expected, payload = fixture(tmp_path)
    assert verify(tmp_path, sign(payload, keys), expected) == {'attestation_verified': True, 'production_accepted': False}


@pytest.mark.parametrize('case', ['wrong_source', 'wrong_artifact', 'wrong_target', 'wrong_challenge', 'wrong_acceptance', 'wrong_deployment', 'wrong_rollback', 'failed_smoke', 'missing_stage', 'reorder', 'tampered_log', 'tampered_signature', 'same_key', 'traversal', 'duplicate_log', 'same_artifact', 'extra_field'])
def test_invalid_receipt_denied(tmp_path, case):
    keys, expected, payload = fixture(tmp_path)
    if case.startswith('wrong_'):
        field = {'source':'source_commit','artifact':'artifact_sha256','target':'target','challenge':'challenge','acceptance':'acceptance_sha256','deployment':'deployment_id','rollback':'rollback_sha256'}[case[6:]]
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
    assert verify(tmp_path, receipt, expected, same_key=case=='same_key') == {'attestation_verified': False, 'production_accepted': False}


def test_symlink_log_denied(tmp_path):
    keys, expected, payload = fixture(tmp_path)
    (tmp_path/'build.log').rename(tmp_path/'actual.log')
    (tmp_path/'build.log').symlink_to('actual.log')
    assert not verify(tmp_path, sign(payload, keys), expected)['attestation_verified']


def test_missing_trusted_context_denied(tmp_path):
    keys, expected, payload = fixture(tmp_path)
    del expected['challenge']
    assert not verify(tmp_path, sign(payload, keys), expected)['attestation_verified']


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
    return sign(payload, keys), expected, paths


def test_release_bundle_binds_actual_files(tmp_path):
    receipt, expected, paths = bundle_fixture(tmp_path)
    result = verify_bundle(receipt, tmp_path, tmp_path / 'auditor.pem', tmp_path / 'owner.pem', expected, paths)
    assert result == {'attestation_verified': True, 'bundle_files_verified': True, 'production_accepted': False}


@pytest.mark.parametrize('role', ['artifact', 'rollback', 'acceptance'])
def test_release_bundle_rejects_replaced_file(tmp_path, role):
    receipt, expected, paths = bundle_fixture(tmp_path)
    (tmp_path / paths[role]).write_bytes(b'replaced fixture')
    result = verify_bundle(receipt, tmp_path, tmp_path / 'auditor.pem', tmp_path / 'owner.pem', expected, paths)
    assert result == {'attestation_verified': True, 'bundle_files_verified': False, 'production_accepted': False}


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
    result = verify_bundle(receipt, tmp_path, tmp_path / 'auditor.pem', tmp_path / 'owner.pem', expected, paths)
    assert not result['bundle_files_verified']
    assert not result['production_accepted']


def test_release_bundle_rejects_stage_log_reuse_even_with_matching_digest(tmp_path):
    receipt, expected, paths = bundle_fixture(tmp_path, reuse_build_log=True)
    result = verify_bundle(receipt, tmp_path, tmp_path / 'auditor.pem', tmp_path / 'owner.pem', expected, paths)
    assert result == {'attestation_verified': True, 'bundle_files_verified': False, 'production_accepted': False}


def test_release_bundle_cli_fails_closed_on_artifact_mismatch(tmp_path):
    receipt, expected, paths = bundle_fixture(tmp_path)
    for name, data in [('receipt', receipt), ('expected', expected), ('bundle-paths', paths)]:
        (tmp_path / f'{name}.json').write_text(json.dumps(data), encoding='utf-8')
    common = [
        sys.executable, '-m', 'scripts.omega_attested_release_chain_v1',
        '--root', str(tmp_path), '--receipt', str(tmp_path / 'receipt.json'),
        '--expected', str(tmp_path / 'expected.json'),
        '--owner-key', str(tmp_path / 'owner.pem'), '--auditor-key', str(tmp_path / 'auditor.pem'),
    ]
    verified = subprocess.run(
        common + ['--bundle-paths', str(tmp_path / 'bundle-paths.json')],
        capture_output=True, text=True, check=True, timeout=15,
    )
    assert json.loads(verified.stdout)['bundle_files_verified']
    (tmp_path / paths['artifact']).write_bytes(b'replaced fixture')
    denied = subprocess.run(
        common + ['--bundle-paths', str(tmp_path / 'bundle-paths.json')],
        capture_output=True, text=True, timeout=15,
    )
    assert denied.returncode == 1
    assert json.loads(denied.stdout) == {
        'attestation_verified': True, 'bundle_files_verified': False, 'production_accepted': False,
    }
    receipt_only = subprocess.run(common, capture_output=True, text=True, check=True, timeout=15)
    assert json.loads(receipt_only.stdout) == {'attestation_verified': True, 'production_accepted': False}
