import hashlib
import secrets
import unittest
from backend.owner_auth import verify_owner

class OwnerAuthTest(unittest.TestCase):
    def test_valid(self):
        token = secrets.token_hex(32)
        self.assertTrue(verify_owner(token, hashlib.sha256(token.encode()).hexdigest()))
    def test_invalid(self):
        token = secrets.token_hex(32)
        digest = hashlib.sha256(token.encode()).hexdigest()
        for bad in (None, True, '', 'a'*64, token.upper(), []):
            self.assertFalse(verify_owner(bad, digest))
        for bad in (None, '', True, 'z'*64):
            self.assertFalse(verify_owner(token, bad))
    def test_short_secret(self):
        self.assertFalse(verify_owner('password', hashlib.sha256(b'password').hexdigest()))
