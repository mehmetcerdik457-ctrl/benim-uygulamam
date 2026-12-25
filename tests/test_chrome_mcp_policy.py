import unittest
from backend.chrome_mcp_policy import allowed
class GuardTest(unittest.TestCase):
 def test_disabled(self): self.assertFalse(allowed(False,True,'list_pages'))
 def test_unverified(self): self.assertFalse(allowed(True,False,'list_pages'))
 def test_allowed(self): self.assertTrue(allowed(True,True,'list_pages'))
 def test_snapshot(self): self.assertTrue(allowed(True,True,'take_snapshot'))
 def test_unknown(self): self.assertFalse(allowed(True,True,'click'))
 def test_string(self): self.assertFalse(allowed('true',True,'list_pages'))
 def test_untrusted_type(self): self.assertFalse(allowed(True,True,[]))
