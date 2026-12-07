"""Acceptance evidence input limits; no real evidence or private keys."""
import io
import unittest
from unittest.mock import patch

from scripts import omega_acceptance_gate as gate


class EvidenceInputLimits(unittest.TestCase):
    def stream(self, data):
        class FakePath:
            def is_symlink(self): return False
            def is_file(self): return True
            def stat(self): return type("Info", (), {"st_size": 0})()
            def read_text(self, **_): return data.decode("utf-8")
            def open(self, *_): return io.BytesIO(data)
        from contextlib import nullcontext
        return FakePath(), patch.object(gate, "_opened_regular",
                                        return_value=nullcontext(io.BytesIO(data)), create=True)

    def test_hash_checks_stream_bytes_against_limit(self):
        path, opened = self.stream(b"abcdef")
        with opened, self.assertRaises(gate.EvidenceError):
            gate._hash_file(path, limit_bytes=5)

    def test_json_checks_stream_bytes_against_limit(self):
        path, opened = self.stream(b"{}   ")
        with opened, self.assertRaises(gate.EvidenceError):
            gate._bounded_json_file(path, max_bytes=4)

    def test_json_at_limit_is_accepted(self):
        path, opened = self.stream(b"{}")
        with opened:
            self.assertEqual(gate._bounded_json_file(path, max_bytes=2), {})
