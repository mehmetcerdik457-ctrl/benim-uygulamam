import hashlib
import secrets
import unittest
from unittest.mock import patch
from backend.mcp_local_config import authorize_local

class LocalConfigTest(unittest.TestCase):
    def test_default_denied(self):
        with patch.dict('os.environ', {}, clear=True):
            self.assertFalse(authorize_local(secrets.token_hex(32), 'list_pages'))
    def test_configured(self):
        token = secrets.token_hex(32)
        with patch.dict('os.environ', {'OMEGA_MCP_ENABLED':'1','OMEGA_MCP_OWNER_DIGEST':hashlib.sha256(token.encode()).hexdigest()}, clear=True):
            self.assertTrue(authorize_local(token, 'list_pages'))
            self.assertFalse(authorize_local(token, 'click'))
            self.assertFalse(authorize_local(secrets.token_hex(32), 'list_pages'))
