"""Security and acceptance checks for the deterministic OMEGA proof gate."""
import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.omega_acceptance_gate import EvidenceError, evaluate, _local_file, _hash_file, _bounded_json_file, _load_catalog, _verify_master_csv, main


def manifest():
    return {"schema": "omega.acceptance.v1", "requirements": [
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

    def test_official_default_manifest(self):
        path = Path(__file__).resolve().parents[1] / 'evidence/omega-100-acceptance.json'
        self.assertEqual(evaluate(json.loads(path.read_text()), self.root)['verified'], 0)

    def test_duplicated_json_property_denied(self):
        bad = self.root/'bad.json'
        bad.write_text('{"schema":"omega.acceptance.v1","schema":"other"}')
        with self.assertRaisesRegex(EvidenceError, "duplicate JSON property"):
            _bounded_json_file(bad)

    def test_nested_json_property_ambiguity_denied(self):
        bad = self.root/'bad.json'
        bad.write_text('{"schema":"omega.acceptance.v1","requirements":[{"id":"A","id":"B"}]}')
        with self.assertRaisesRegex(EvidenceError, "duplicate JSON property"):
            _bounded_json_file(bad)

    def test_nonfinite_json_value_denied(self):
        bad = self.root/'bad.json'
        bad.write_text('{"schema":"omega.acceptance.v1","requirements":NaN}')
        with self.assertRaisesRegex(EvidenceError, "nonfinite JSON"):
            _bounded_json_file(bad)

    def test_unexpected_unsigned_proof_field_denied(self):
        m = manifest()
        m["requirements"][0].update(status="VERIFIED", proof={
            "source_commit":"a"*40, "test_log_path":"test.log",
            "test_log_sha256":"0"*64, "run_id":"run-1",
            "reviewer":"independent-auditor","device":"linux-x86_64",
            "owner_accepted":True,"signature":"not-signed",
            "owner_signature":"not-signed","requirement_sha256":_load_catalog()["OMEGA-001"]["description_sha256"],"override_release":True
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
            'source_commit':'a'*40, 'test_log_path':'test.log',
            'test_log_sha256':_hash_file(log),'run_id':'run-1',
            'reviewer':'auditor-A','device':'linux-x86_64','requirement_sha256':_load_catalog()['OMEGA-001']['description_sha256'],
            'owner_accepted':True,'signature':'garbage','owner_signature':'garbage'})
        r = evaluate(m, self.root)
        self.assertEqual(r['verified'],0)
        self.assertIn('not configured',r['findings'][0]['reason'])

    def test_invalid_attestation_signature_denied(self):
        m = manifest(); log=self.root/'test.log';log.write_text('PASS\n')
        key = self.root/'pub.pem';key.write_text('invalid-key')
        owner_key = self.root/'owner.pem';owner_key.write_text('invalid-key')
        m['requirements'][0].update(status='VERIFIED',proof={
            'source_commit':'a'*40,'test_log_path':'test.log',
            'test_log_sha256':_hash_file(log),'run_id':'run-1',
            'reviewer':'auditor-B','device':'linux','owner_accepted':True,'requirement_sha256':_load_catalog()['OMEGA-001']['description_sha256'],
            'signature':base64.b64encode(b'fake-signature').decode(), 'owner_signature':base64.b64encode(b'fake-signature').decode()})
        self.assertEqual(evaluate(m,self.root,key,owner_key)['verified'],0)

    def test_correct_external_ed25519_signature(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        m = manifest(); log=self.root/'test.log'; log.write_text('PASS\n')
        p={'source_commit':'a'*40,'test_log_path':'test.log','test_log_sha256':_hash_file(log),
           'run_id':'run-1','reviewer':'auditor','device':'linux','owner_accepted':True,'requirement_sha256':_load_catalog()['OMEGA-001']['description_sha256']}
        priv=Ed25519PrivateKey.generate();key=self.root/'pub.pem'
        owner=Ed25519PrivateKey.generate();owner_key=self.root/'owner.pem'
        key.write_bytes(priv.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        owner_key.write_bytes(owner.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        msg=json.dumps({'requirement_id':'OMEGA-001','proof':p},sort_keys=True,separators=(',',':')).encode()
        p['signature']=base64.b64encode(priv.sign(msg)).decode()
        p['owner_signature']=base64.b64encode(owner.sign(msg)).decode()
        m['requirements'][0].update(status='VERIFIED',proof=p)
        r=evaluate(m,self.root,key,owner_key)
        self.assertEqual((r['verified'],r['blocked']),(1,99))
        self.assertEqual(evaluate(m,self.root,key,key)['verified'],0)
        p['owner_signature'] = base64.b64encode(priv.sign(msg)).decode()
        self.assertEqual(evaluate(m,self.root,key,owner_key)['verified'],0)
        p['owner_signature']=base64.b64encode(owner.sign(msg)).decode()
        m['requirements'][1].update(status='VERIFIED',proof=p)
        self.assertEqual(evaluate(m,self.root,key,owner_key)['verified'],1)
        p['test_log_sha256']='0'*64
        self.assertEqual(evaluate(m,self.root,key,owner_key)['verified'],0)

    def test_100_signatures_cannot_certify_production_without_deploy_proof(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        m = manifest()
        logfile = self.root/'test.log'
        logfile.write_text('controlled positive proof fixture only, NOT DEPLOYMENT\n')
        auditor = Ed25519PrivateKey.generate()
        owner = Ed25519PrivateKey.generate()
        auditor_key = self.root/'auditor.pub.pem'
        owner_key = self.root/'owner.pub.pem'
        auditor_key.write_bytes(auditor.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        owner_key.write_bytes(owner.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        for row in m['requirements']:
            signed = {'source_commit':'a'*40,'test_log_path':'test.log',
                'test_log_sha256':_hash_file(logfile),'run_id':'fixture-run',
                'reviewer':'test-auditor','device':'test-fixture','owner_accepted':True,'requirement_sha256':_load_catalog()[row['id']]['description_sha256']}
            message = json.dumps({'requirement_id':row['id'],'proof':signed},
                sort_keys=True,separators=(',',':')).encode('utf-8')
            signed['signature'] = base64.b64encode(auditor.sign(message)).decode('ascii')
            signed['owner_signature'] = base64.b64encode(owner.sign(message)).decode('ascii')
            row.update(status='VERIFIED',proof=signed)
        result = evaluate(m,self.root,auditor_key,owner_key)
        self.assertEqual(result['verified'],100)
        self.assertTrue(result['requirements_verified'])
        self.assertFalse(result['production_accepted'])
        self.assertEqual(result['production_admission'],'DENIED_NO_DEPLOYMENT_ATTESTATION')
        manifest_path = self.root/'fixture-manifest.json'
        manifest_path.write_text(json.dumps(m))
        cli = ['--manifest',str(manifest_path),'--evidence-root',str(self.root),
               '--trusted-pubkey',str(auditor_key),'--owner-pubkey',str(owner_key)]
        with patch('sys.stdout'):
            self.assertEqual(main(cli+['--enforce-requirements']),0)
            self.assertEqual(main(cli+['--enforce']),1)

    def test_no_owner_approval(self):
        m=manifest();m['requirements'][0].update(status='VERIFIED',proof={
            'source_commit':'a'*40,'test_log_path':'test.log','test_log_sha256':'0'*64,
            'run_id':'run','reviewer':'rev','device':'linux','owner_accepted':False,'requirement_sha256':_load_catalog()['OMEGA-001']['description_sha256'],'signature':'foo','owner_signature':'foo'})
        self.assertIn('owner',evaluate(m,self.root)['findings'][0]['reason'])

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
            'source_commit':'a'*40,'test_log_path':{},'test_log_sha256':'0'*64,
            'run_id':'run','reviewer':'reviewer','device':'linux',
            'owner_accepted':True,'signature':'foo','owner_signature':'foo'})
        self.assertEqual(evaluate(m,self.root)['verified'],0)


if __name__=='__main__':unittest.main()


class ScopedReviewTests(unittest.TestCase):
    def setUp(self):
        import hashlib
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.manifest = manifest()
        (self.root/"log.txt").write_bytes(b"local fixture only")
        self.keys = [Ed25519PrivateKey.generate() for _ in range(2)]
        self.pem = [self.root/"auditor.pem", self.root/"owner.pem"]
        for path, key in zip(self.pem,self.keys):
            path.write_bytes(key.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        self.expected = dict(source_commit="46037de9d9889dd62a32120cbe0315cc58a5eaf8", run_id="fixture-run-12",
                             test_log_sha256=_hash_file(self.root/"log.txt"), device="fixture", reviewer="fixture-reviewer")
        self.scope = dict(schema="omega.acceptance.review-scope.v1",
                         requirements={"OMEGA-029":self.expected.copy()},
                         auditor_key_sha256=hashlib.sha256(self.keys[0].public_key().public_bytes_raw()).hexdigest(),
                         owner_key_sha256=hashlib.sha256(self.keys[1].public_key().public_bytes_raw()).hexdigest())

    def run_proof(self, field=None,value=None, keys=None):
        row = self.manifest["requirements"][28]
        proof = self.expected | dict(requirement_sha256=_load_catalog()[row["id"]]["description_sha256"],
                                     test_log_path="log.txt",owner_accepted=True)
        if field:
            proof[field]=value
        msg = json.dumps({"requirement_id":row["id"],"proof":proof},sort_keys=True,separators=(",",":")).encode()
        proof["signature"],proof["owner_signature"]=[base64.b64encode(k.sign(msg)).decode() for k in (keys or self.keys)]
        row.update(status="VERIFIED",proof=proof)
        return evaluate(self.manifest,self.root,*self.pem,review_scope=self.scope)

    def test_scope_complements_existing_signature_contract(self):
        result = self.run_proof()
        self.assertEqual(result["review_mode"],"SCOPED_OFFLINE")
        self.assertEqual(result["verified"],1)
        self.assertFalse(result["production_accepted"])

    def test_valid_signatures_wrong_run_or_candidate_or_device_rejected(self):
        for field,value in (("run_id","wrong-run"),("source_commit","a"*40),("device","wrong-device"),("reviewer","other")):
            with self.subTest(field=field):
                self.assertIn("pinned test scope",self.run_proof(field,value)["findings"][28]["reason"])

    def test_swapped_key_pins_rejected(self):
        self.scope["auditor_key_sha256"],self.scope["owner_key_sha256"]=self.scope["owner_key_sha256"],self.scope["auditor_key_sha256"]
        self.assertIn("trust roots do not match",self.run_proof()["findings"][28]["reason"])

    def test_scope_digest_must_be_independently_pinned(self):
        import hashlib
        from scripts.omega_acceptance_gate import load_review_scope
        raw=json.dumps(self.scope).encode()
        path=self.root/"scope.json"
        path.write_bytes(raw)
        self.assertEqual(load_review_scope(path,hashlib.sha256(raw).hexdigest()),self.scope)
        with self.assertRaisesRegex(EvidenceError,"scope SHA256 mismatch"):
            load_review_scope(path,"0"*64)
