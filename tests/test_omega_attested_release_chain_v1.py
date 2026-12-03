import base64
import hashlib
import importlib
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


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
