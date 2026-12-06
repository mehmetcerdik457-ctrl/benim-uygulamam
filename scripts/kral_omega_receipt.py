"""Validate offline KRAL -> OMEGA engineering evidence; never grants acceptance.

Usage: python scripts/kral_omega_receipt.py RECEIPT KRAL_SHA OMEGA_SHA [ARTIFACT]
       python scripts/kral_omega_receipt.py --self-test
Both expected commit SHAs must come from trusted checkout pins, not the receipt.
"""
import hashlib
import hmac
import io
import json
import re
import sys
import unittest

LIMIT = 65536
ARTIFACT_LIMIT = 64 * 1024 * 1024
CHUNK_SIZE = 64 * 1024
SCHEMA = "kral-omega-engineering-v1"
FIELDS = {"schema", "kral_commit", "omega_commit", "suite",
          "artifact_sha256", "tests_total", "tests_passed", "mode"}
SUITES = {"python-unit", "android-emulator", "contract-fixture", "source-inspection"}


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def _digest(value, length):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{%d}" % length, value)


def verify_artifact(stream, declared_sha256, *, limit=ARTIFACT_LIMIT):
    """Check the caller-supplied bytes against the receipt, not authenticity."""
    digest = hashlib.sha256()
    remaining = limit
    while True:
        chunk = stream.read(min(CHUNK_SIZE, remaining + 1))
        if not chunk:
            break
        remaining -= len(chunk)
        if remaining < 0:
            raise ValueError("artifact too large")
        digest.update(chunk)
    if not hmac.compare_digest(digest.hexdigest(), declared_sha256):
        raise ValueError("artifact digest mismatch")
    return True


def assess(raw, kral_sha, omega_sha, *, artifact=None):
    if len(raw) > LIMIT:
        raise ValueError("receipt too large")
    if not _digest(kral_sha, 40) or not _digest(omega_sha, 40):
        raise ValueError("invalid checkout pins")
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
    if not isinstance(doc, dict) or doc.keys() != FIELDS:
        raise ValueError("unexpected receipt schema")
    if doc["schema"] != SCHEMA or doc["mode"] != "offline":
        raise ValueError("unsupported receipt mode")
    if (doc["kral_commit"], doc["omega_commit"]) != (kral_sha, omega_sha):
        raise ValueError("checkout mismatch")
    if not isinstance(doc["suite"], str) or doc["suite"] not in SUITES:
        raise ValueError("unknown suite")
    if not _digest(doc["artifact_sha256"], 64):
        raise ValueError("invalid declared artifact digest")
    total, passed = doc["tests_total"], doc["tests_passed"]
    if type(total) is not int or type(passed) is not int or not 0 <= passed <= total <= 100000:
        raise ValueError("invalid counts")
    return {
        "classification": "ENGINEERING_ONLY" if total and passed == total else "INCOMPLETE",
        "acceptance": "NOT_EVALUATED",
        "artifact_verified": artifact is not None and verify_artifact(artifact, doc["artifact_sha256"]),
        "kral_commit": kral_sha,
        "omega_commit": omega_sha,
        "suite": doc["suite"],
        "tests_total": total,
        "tests_passed": passed,
    }


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.doc = dict(schema=SCHEMA, kral_commit="1"*40, omega_commit="2"*40,
                        mode="offline", suite="python-unit", artifact_sha256="3"*64,
                        tests_total=10, tests_passed=10)

    def assess(self):
        return assess(json.dumps(self.doc).encode(), "1"*40, "2"*40)

    def test_complete_cannot_grant_acceptance(self):
        result = self.assess()
        self.assertEqual(result["classification"], "ENGINEERING_ONLY")
        self.assertEqual(result["acceptance"], "NOT_EVALUATED")
        self.assertFalse(result["artifact_verified"])

    def test_artifact_digest_matches_and_does_not_grant_acceptance(self):
        payload = b"immutable test evidence"
        self.doc["artifact_sha256"] = hashlib.sha256(payload).hexdigest()
        raw = json.dumps(self.doc).encode()
        result = assess(raw, "1"*40, "2"*40, artifact=io.BytesIO(payload))
        self.assertTrue(result["artifact_verified"])
        self.assertEqual(result["acceptance"], "NOT_EVALUATED")
        for tampered in (payload + b"x", payload[:-1], b""):
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                assess(raw, "1"*40, "2"*40, artifact=io.BytesIO(tampered))

    def test_artifact_limit(self):
        payload = b"a" * (CHUNK_SIZE + 1)
        digest = hashlib.sha256(payload).hexdigest()
        self.assertTrue(verify_artifact(io.BytesIO(payload), digest, limit=len(payload)))
        stream = io.BytesIO(payload + b"bc")
        with self.assertRaisesRegex(ValueError, "too large"):
            verify_artifact(stream, digest, limit=len(payload))
        self.assertEqual(stream.tell(), len(payload) + 1)

    def test_source_inspection_is_engineering_only(self):
        self.doc.update(suite="source-inspection", tests_total=50, tests_passed=50)
        self.assertEqual(self.assess()["classification"], "ENGINEERING_ONLY")
        self.assertEqual(self.assess()["acceptance"], "NOT_EVALUATED")
        self.doc["suite"] = "unrecognized"
        with self.assertRaisesRegex(ValueError, "unknown suite"):
            self.assess()

    def test_checkout_mismatch(self):
        self.doc["omega_commit"] = "4"*40
        with self.assertRaises(ValueError):
            self.assess()

    def test_live_and_extra_fields_rejected(self):
        self.doc["mode"] = "live"
        with self.assertRaises(ValueError):
            self.assess()
        self.doc["mode"] = "offline"
        self.doc["acceptance"] = "PASS"
        with self.assertRaises(ValueError):
            self.assess()

    def test_zero_or_incomplete_not_complete(self):
        for total, passed in [(0, 0), (10, 9)]:
            self.doc.update(tests_total=total, tests_passed=passed)
            self.assertEqual(self.assess()["classification"], "INCOMPLETE")

    def test_bad_counts_and_digest(self):
        for passed in [True, -1, 11]:
            self.doc["tests_passed"] = passed
            with self.assertRaises(ValueError):
                self.assess()
        self.doc["tests_passed"] = 10
        self.doc["artifact_sha256"] = "invalid"
        with self.assertRaises(ValueError):
            self.assess()

    def test_duplicate_and_oversized(self):
        raw = json.dumps(self.doc).encode()
        for payload in [raw[:-1]+b', "mode":"offline"}', b" "*(LIMIT+1)]:
            with self.assertRaises(ValueError):
                assess(payload, "1"*40, "2"*40)


def main(args):
    if args == ["--self-test"]:
        return 0 if unittest.main(argv=[sys.argv[0]], exit=False).result.wasSuccessful() else 1
    if len(args) not in (3, 4):
        return 2
    filename, kral_sha, omega_sha = args[:3]
    try:
        with open(filename, "rb") as receipt:
            raw = receipt.read(LIMIT+1)
        if len(args) == 4:
            with open(args[3], "rb") as artifact:
                result = assess(raw, kral_sha, omega_sha, artifact=artifact)
        else:
            result = assess(raw, kral_sha, omega_sha)
    except (OSError, ValueError, RecursionError):
        print("Invalid KRAL engineering receipt", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0 if result["classification"] == "ENGINEERING_ONLY" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
