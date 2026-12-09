"""Security and acceptance checks for the deterministic OMEGA proof gate."""
import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.omega_acceptance_gate import EvidenceError, evaluate, _local_file, _hash_file, _bounded_json_file, _load_catalog, _verify_master_csv, main

PIN_COMMIT = "a" * 40
PIN_TREE = "b" * 40
PIN_SCOPE = "mehmetcerdik457-ctrl/benim-uygulamam#164"
SIGNATURE_FIELDS = {"signature", "owner_signature", "execution_signature"}


def sign_proof(requirement_id, proof, auditor, owner, execution):
    execution_fields = ("scope", "source_commit", "source_tree", "requirement_sha256",
                        "test_log_sha256", "run_id", "device")
    execution_payload = {name: proof[name] for name in execution_fields}
    execution_message = json.dumps(
        {"schema": "omega.execution-attestation.v2", "requirement_id": requirement_id,
         "proof": execution_payload}, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False).encode("utf-8")
    proof["execution_signature"] = base64.b64encode(execution.sign(execution_message)).decode("ascii")
    unsigned = {key: value for key, value in proof.items() if key not in SIGNATURE_FIELDS}
    message = json.dumps({"requirement_id": requirement_id, "proof": unsigned},
                         sort_keys=True, separators=(",", ":")).encode("utf-8")
    proof["signature"] = base64.b64encode(auditor.sign(message)).decode("ascii")
    proof["owner_signature"] = base64.b64encode(owner.sign(message)).decode("ascii")
    return proof


def sign_owner_auditor(requirement_id, proof, auditor, owner):
    unsigned = {key: value for key, value in proof.items() if key not in SIGNATURE_FIELDS}
    message = json.dumps({"requirement_id": requirement_id, "proof": unsigned},
                         sort_keys=True, separators=(",", ":")).encode("utf-8")
    proof["signature"] = base64.b64encode(auditor.sign(message)).decode("ascii")
    proof["owner_signature"] = base64.b64encode(owner.sign(message)).decode("ascii")
    return proof


def manifest():
    return {"schema": "omega.acceptance.v3", "requirements": [
        {"id": f"OMEGA-{i:03d}", "status": "BLOCKED", "reason": "missing independent acceptance"}
        for i in range(1, 101)]}


class ProofGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_all_100_fingerprints_are_pinned(self):
        catalog = _load_catalog()
        self.assertEqual(len(catalog), 100)
        self.assertEqual(catalog["OMEGA-001"]["description_sha256"], "e7996a9da3de32805c5b7b7efbe3b08563d730c45b8aac18a9c0a536f78dd2a5")
        self.assertEqual(catalog["OMEGA-100"]["description_sha256"], "526a868e7e698213560e81a3df7d07b5ac993a4834854430f3e19188f6d58f3b")

    def test_wrong_private_master_csv_phase_denied(self):
        p = self.root / "master.csv"
        p.write_text("MADDE,FAZ,ÖZGÜN GEREKSİNİM\n1,Fake,Fake\n",encoding="utf-8")
        with self.assertRaisesRegex(EvidenceError, "phase mismatch"):
            _verify_master_csv(p,_load_catalog())

    def test_wrong_private_master_csv_description_denied(self):
        import csv
        p = self.root / "master.csv"
        with p.open("w",encoding="utf-8",newline="") as f:
            w = csv.writer(f); w.writerow(["MADDE","FAZ","ÖZGÜN GEREKSİNİM"])
            w.writerow(["1",_load_catalog()["OMEGA-001"]["phase"],"changed requirement text"])
        with self.assertRaisesRegex(EvidenceError,"fingerprint mismatch"):
            _verify_master_csv(p,_load_catalog())

    def test_100_unique_blocked(self):
        report = evaluate(manifest(), self.root)
        self.assertEqual((report['evaluated'], report['verified'], report['blocked']), (100, 0, 100))
        self.assertFalse(report['production_accepted'])

    def test_trusted_source_pins_are_a_pair_and_well_formed(self):
        with self.assertRaisesRegex(EvidenceError, "both trusted source commit and tree pins"):
            evaluate(manifest(), self.root, expected_source_commit=PIN_COMMIT)
        with self.assertRaisesRegex(EvidenceError, "invalid trusted source commit pin"):
            evaluate(manifest(), self.root, expected_source_commit=42, expected_source_tree=PIN_TREE)

    def test_legacy_v1_schema_rejected(self):
        m = manifest(); m['schema'] = 'omega.acceptance.v2'
        with self.assertRaisesRegex(EvidenceError, 'invalid acceptance schema'):
            evaluate(m, self.root)

    def test_official_default_manifest(self):
        path = Path(__file__).resolve().parents[1] / 'evidence/omega-100-acceptance.json'
        self.assertEqual(evaluate(json.loads(path.read_text()), self.root)['verified'], 0)

    def test_duplicated_json_property_denied(self):
        bad = self.root/'bad.json'
        bad.write_text('{"schema":"omega.acceptance.v3","schema":"other"}')
        with self.assertRaisesRegex(EvidenceError, "duplicate JSON property"):
            _bounded_json_file(bad)

    def test_nested_json_property_ambiguity_denied(self):
        bad = self.root/'bad.json'
        bad.write_text('{"schema":"omega.acceptance.v3","requirements":[{"id":"A","id":"B"}]}')
        with self.assertRaisesRegex(EvidenceError, "duplicate JSON property"):
            _bounded_json_file(bad)

    def test_nonfinite_json_value_denied(self):
        bad = self.root/'bad.json'
        bad.write_text('{"schema":"omega.acceptance.v3","requirements":NaN}')
        with self.assertRaisesRegex(EvidenceError, "nonfinite JSON"):
            _bounded_json_file(bad)

    def test_unexpected_unsigned_proof_field_denied(self):
        m = manifest()
        m["requirements"][0].update(status="VERIFIED", proof={
            "scope":PIN_SCOPE,"source_commit":PIN_COMMIT, "source_tree":PIN_TREE, "test_log_path":"test.log",
            "test_log_sha256":"0"*64, "run_id":"run-1",
            "reviewer":"independent-auditor","device":"linux-x86_64",
            "owner_accepted":True,"signature":"not-signed",
            "owner_signature":"not-signed","execution_signature":"not-signed",
            "requirement_sha256":_load_catalog()["OMEGA-001"]["description_sha256"],"override_release":True
        })
        report = evaluate(m,self.root)
        self.assertEqual(report["verified"],0)
        self.assertIn("unexpected unsigned",report["findings"][0]["reason"])

    def test_missing_rejected(self):
        m = manifest(); m['requirements'].pop();
        with self.assertRaises(EvidenceError): evaluate(m, self.root)

    def test_duplicate_rejected(self):
        m = manifest(); m['requirements'][99]['id'] = 'OMEGA-001'
        with self.assertRaises(EvidenceError): evaluate(m, self.root)

    def test_wrong_order_rejected(self):
        m = manifest(); m['requirements'].reverse()
        with self.assertRaises(EvidenceError): evaluate(m, self.root)

    def test_invented_101_rejected(self):
        m = manifest(); m['requirements'][0]['id'] = 'OMEGA-101'
        with self.assertRaises(EvidenceError): evaluate(m, self.root)

    def test_unrecognized_verdict_rejected(self):
        m = manifest(); m['requirements'][0]['status'] = 'ACCEPTED'
        with self.assertRaises(EvidenceError): evaluate(m, self.root)

    def test_blocked_must_have_reason(self):
        m = manifest(); m['requirements'][0]['reason'] = '  '
        with self.assertRaises(EvidenceError): evaluate(m, self.root)

    def test_signed_label_without_proof_blocked(self):
        m = manifest(); m['requirements'][0]['status'] = 'VERIFIED'
        report = evaluate(m, self.root)
        self.assertEqual(report['verified'], 0)
        self.assertIn('proof', report['findings'][0]['reason'])

    def test_unsigned_local_log_not_accepted(self):
        m = manifest(); log = self.root/'test.log'; log.write_text('PASS\n')
        m['requirements'][0].update(status='VERIFIED', proof={
            'scope':PIN_SCOPE,'source_commit':PIN_COMMIT, 'source_tree':PIN_TREE, 'test_log_path':'test.log',
            'test_log_sha256':_hash_file(log),'run_id':'run-1',
            'reviewer':'auditor-A','device':'linux-x86_64','requirement_sha256':_load_catalog()['OMEGA-001']['description_sha256'],
            'owner_accepted':True,'signature':'garbage','owner_signature':'garbage',
            'execution_signature':'garbage'})
        r = evaluate(m, self.root, expected_source_commit=PIN_COMMIT,
                     expected_source_tree=PIN_TREE, expected_scope=PIN_SCOPE)
        self.assertEqual(r['verified'],0)
        self.assertIn('not configured',r['findings'][0]['reason'])

    def test_invalid_attestation_signature_denied(self):
        m = manifest(); log=self.root/'test.log';log.write_text('PASS\n')
        key = self.root/'pub.pem';key.write_text('invalid-key')
        owner_key = self.root/'owner.pem';owner_key.write_text('invalid-key')
        m['requirements'][0].update(status='VERIFIED',proof={
            'scope':PIN_SCOPE,'source_commit':PIN_COMMIT,'source_tree':PIN_TREE,'test_log_path':'test.log',
            'test_log_sha256':_hash_file(log),'run_id':'run-1',
            'reviewer':'auditor-B','device':'linux','owner_accepted':True,'requirement_sha256':_load_catalog()['OMEGA-001']['description_sha256'],
            'signature':base64.b64encode(b'fake-signature').decode(), 'owner_signature':base64.b64encode(b'fake-signature').decode(),
            'execution_signature':base64.b64encode(b'fake-signature').decode()})
        self.assertEqual(evaluate(m,self.root,key,owner_key,PIN_COMMIT,PIN_TREE,key,PIN_SCOPE)['verified'],0)

    def test_correct_three_independent_signatures(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        m = manifest(); log=self.root/'test.log'; log.write_text('PASS\n')
        p={'scope':PIN_SCOPE,'source_commit':PIN_COMMIT,'source_tree':PIN_TREE,
           'test_log_path':'test.log','test_log_sha256':_hash_file(log),
           'run_id':'run-1','reviewer':'auditor','device':'linux','owner_accepted':True,
           'requirement_sha256':_load_catalog()['OMEGA-001']['description_sha256']}
        priv=Ed25519PrivateKey.generate();key=self.root/'pub.pem'
        owner=Ed25519PrivateKey.generate();owner_key=self.root/'owner.pem'
        execution=Ed25519PrivateKey.generate();execution_key=self.root/'execution.pem'
        key.write_bytes(priv.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        owner_key.write_bytes(owner.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        execution_key.write_bytes(execution.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        sign_proof('OMEGA-001',p,priv,owner,execution)
        m['requirements'][0].update(status='VERIFIED',proof=p)
        r=evaluate(m,self.root,key,owner_key,PIN_COMMIT,PIN_TREE,execution_key,PIN_SCOPE)
        self.assertEqual((r['verified'],r['blocked']),(1,99))
        self.assertEqual(evaluate(m,self.root,key,owner_key)['verified'],0)
        self.assertEqual(evaluate(m,self.root,key,owner_key,'c'*40,PIN_TREE,execution_key,PIN_SCOPE)['verified'],0)
        self.assertEqual(evaluate(m,self.root,key,owner_key,PIN_COMMIT,'d'*40,execution_key,PIN_SCOPE)['verified'],0)
        self.assertEqual(evaluate(m,self.root,key,key,PIN_COMMIT,PIN_TREE,execution_key,PIN_SCOPE)['verified'],0)
        self.assertEqual(evaluate(m,self.root,key,owner_key,PIN_COMMIT,PIN_TREE,execution_key,'another/repo#1')['verified'],0)
        self.assertEqual(evaluate(m,self.root,key,owner_key,PIN_COMMIT,PIN_TREE,key,PIN_SCOPE)['verified'],0)
        p['owner_signature'] = base64.b64encode(priv.sign(b'wrong')).decode()
        self.assertEqual(evaluate(m,self.root,key,owner_key,PIN_COMMIT,PIN_TREE,execution_key,PIN_SCOPE)['verified'],0)
        sign_proof('OMEGA-001',p,priv,owner,execution)
        p2=dict(p)
        p2['requirement_sha256']=_load_catalog()['OMEGA-002']['description_sha256']
        sign_proof('OMEGA-002',p2,priv,owner,execution)
        m['requirements'][1].update(status='VERIFIED',proof=p2)
        self.assertEqual(evaluate(m,self.root,key,owner_key,PIN_COMMIT,PIN_TREE,execution_key,PIN_SCOPE)['verified'],2)
        p2['test_log_sha256']='0'*64
        self.assertEqual(evaluate(m,self.root,key,owner_key,PIN_COMMIT,PIN_TREE,execution_key,PIN_SCOPE)['verified'],1)

    def test_execution_signature_binds_scope_run_and_device(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        m=manifest(); log=self.root/'test.log'; log.write_text('PASS\n')
        auditor=Ed25519PrivateKey.generate(); owner=Ed25519PrivateKey.generate(); execution=Ed25519PrivateKey.generate()
        paths=[]
        for name,key in [('auditor',auditor),('owner',owner),('execution',execution)]:
            p=self.root/(name+'.pem'); p.write_bytes(key.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo)); paths.append(p)
        proof={'scope':PIN_SCOPE,'source_commit':PIN_COMMIT,'source_tree':PIN_TREE,'test_log_path':'test.log',
               'test_log_sha256':_hash_file(log),'run_id':'trusted-run-1','reviewer':'reviewer',
               'device':'runner-x64','owner_accepted':True,
               'requirement_sha256':_load_catalog()['OMEGA-001']['description_sha256']}
        sign_proof('OMEGA-001',proof,auditor,owner,execution)
        m['requirements'][0].update(status='VERIFIED',proof=proof)
        self.assertEqual(evaluate(m,self.root,paths[0],paths[1],PIN_COMMIT,PIN_TREE,paths[2],PIN_SCOPE)['verified'],1)
        for field, forged in [('run_id','forged-run'),('device','forged-device'),('scope','another/repo#1')]:
            original=proof[field]; proof[field]=forged
            sign_owner_auditor('OMEGA-001',proof,auditor,owner)
            scope_pin = forged if field == 'scope' else PIN_SCOPE
            self.assertEqual(evaluate(m,self.root,paths[0],paths[1],PIN_COMMIT,PIN_TREE,paths[2],scope_pin)['verified'],0)
            proof[field]=original
            sign_proof('OMEGA-001',proof,auditor,owner,execution)

    def test_100_signatures_cannot_certify_production_without_deploy_proof(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        m = manifest()
        logfile = self.root/'test.log'
        logfile.write_text('controlled positive proof fixture only, NOT DEPLOYMENT\n')
        auditor = Ed25519PrivateKey.generate()
        owner = Ed25519PrivateKey.generate()
        execution = Ed25519PrivateKey.generate()
        auditor_key = self.root/'auditor.pub.pem'
        owner_key = self.root/'owner.pub.pem'
        execution_key = self.root/'execution.pub.pem'
        auditor_key.write_bytes(auditor.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        owner_key.write_bytes(owner.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        execution_key.write_bytes(execution.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        for row in m['requirements']:
            signed = {'scope':PIN_SCOPE,'source_commit':PIN_COMMIT,'source_tree':PIN_TREE,
                'test_log_path':'test.log','test_log_sha256':_hash_file(logfile),'run_id':'fixture-run',
                'reviewer':'test-auditor','device':'test-fixture','owner_accepted':True,
                'requirement_sha256':_load_catalog()[row['id']]['description_sha256']}
            sign_proof(row['id'],signed,auditor,owner,execution)
            row.update(status='VERIFIED',proof=signed)
        result = evaluate(m,self.root,auditor_key,owner_key,PIN_COMMIT,PIN_TREE,execution_key,PIN_SCOPE)
        self.assertEqual(result['verified'],100)
        self.assertTrue(result['requirements_verified'])
        self.assertFalse(result['production_accepted'])
        self.assertEqual(result['production_admission'],'DENIED_NO_DEPLOYMENT_ATTESTATION')
        manifest_path = self.root/'fixture-manifest.json'
        manifest_path.write_text(json.dumps(m))
        cli = ['--manifest',str(manifest_path),'--evidence-root',str(self.root),
               '--trusted-pubkey',str(auditor_key),'--owner-pubkey',str(owner_key),
               '--execution-pubkey',str(execution_key),
               '--expected-source-commit',PIN_COMMIT,'--expected-source-tree',PIN_TREE,
               '--expected-scope',PIN_SCOPE]
        with patch('sys.stdout'):
            self.assertEqual(main(cli+['--enforce-requirements']),0)
            self.assertEqual(main(cli+['--enforce']),1)
            self.assertEqual(main(cli[:-8]+['--enforce-requirements']),1)

    def test_no_owner_approval(self):
        m=manifest();m['requirements'][0].update(status='VERIFIED',proof={
            'scope':PIN_SCOPE,'source_commit':PIN_COMMIT,'source_tree':PIN_TREE,'test_log_path':'test.log','test_log_sha256':'0'*64,
            'run_id':'run','reviewer':'rev','device':'linux','owner_accepted':False,
            'requirement_sha256':_load_catalog()['OMEGA-001']['description_sha256'],
            'execution_signature':'foo',
            'signature':'foo','owner_signature':'foo'})
        self.assertIn('owner',evaluate(m,self.root,expected_source_commit=PIN_COMMIT,
                                      expected_source_tree=PIN_TREE,expected_scope=PIN_SCOPE)['findings'][0]['reason'])

    def test_traversal_denied(self):
        for name in ('../secret','/etc/passwd','a/../../tmp/x','C:\\secret','./x'):
            with self.subTest(name=name), self.assertRaises(EvidenceError): _local_file(self.root,name)

    def test_symlink_denied(self):
        (self.root/'log').write_text('123')
        (self.root/'alias').symlink_to('log')
        with self.assertRaises(EvidenceError):_local_file(self.root,'alias')

    def test_huge_log_rejected(self):
        log=self.root/'huge';log.write_bytes(b'x'*1025)
        with self.assertRaises(EvidenceError):_hash_file(log,limit_bytes=1024)

    def test_malformed_json_error_and_exit_code(self):
        inp=self.root/'in.json';inp.write_text('{')
        with patch('sys.stdout'):
            self.assertEqual(main(['--manifest',str(inp)]),2)

    def test_enforce_denies_no_100(self):
        inp=self.root/'in.json';inp.write_text(json.dumps(manifest()))
        with patch('sys.stdout'):
            self.assertEqual(main(['--manifest',str(inp),'--enforce']),1)
            self.assertEqual(main(['--manifest',str(inp)]),0)

    def test_malformed_attested_proof_does_not_crash(self):
        m=manifest();m['requirements'][0].update(status='VERIFIED',proof={
            'scope':PIN_SCOPE,'source_commit':PIN_COMMIT,'source_tree':PIN_TREE,'test_log_path':{},'test_log_sha256':'0'*64,
            'run_id':'run','reviewer':'reviewer','device':'linux',
            'owner_accepted':True,'signature':'foo','owner_signature':'foo'})
        self.assertEqual(evaluate(m,self.root)['verified'],0)


if __name__=='__main__':unittest.main()
