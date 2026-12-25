import unittest, secrets, hashlib
from backend.mcp_gate import authorize
class GateTest(unittest.TestCase):
    def test_gate(self):
        token=secrets.token_hex(32)
        digest=hashlib.sha256(token.encode()).hexdigest()
        self.assertTrue(authorize(True, token, digest, 'list_pages'))
        self.assertTrue(authorize(True, token, digest, 'take_snapshot'))
        self.assertFalse(authorize(True, True, digest, 'list_pages'))
        self.assertFalse(authorize(True, token, None, 'list_pages'))
        self.assertFalse(authorize(False, token, digest, 'list_pages'))
        self.assertFalse(authorize(True, token, digest, 'click'))
