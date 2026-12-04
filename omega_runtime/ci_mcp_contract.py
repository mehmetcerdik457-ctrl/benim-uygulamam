"""Verify the bounded client with the actual exported V34 stdio server."""

import hashlib
import json
import subprocess
import time
import unittest
from unittest.mock import Mock, patch

from omega_runtime import mcp_client


class LocalMcpTests(unittest.TestCase):
    def invoke(self, action, data=None):
        return subprocess.run(
            [str(mcp_client.ROOT / "scripts/omega-mcp.sh"), action],
            input=data, capture_output=True, check=False, timeout=8,
        )

    def test_real_stdio_catalog_is_limited_to_fixture_hashing(self):
        response = self.invoke("list")
        self.assertEqual(response.returncode, 0, response.stderr)
        result = json.loads(response.stdout)
        self.assertEqual((result["server"], result["protocol"], result["transport"]),
                         ("omega-local-v34", "2025-03-26", "stdio"))
        self.assertEqual([t["name"] for t in result["tools"]], ["sha256_text"])
        self.assertEqual(result["tools"][0]["access"], "read_only")

    def test_real_stdio_hash_preserves_exact_utf8_and_newlines(self):
        data = "İzole OMEGA\nİkinci satır\n".encode()
        response = self.invoke("hash", data)
        self.assertEqual(response.returncode, 0, response.stderr)
        self.assertEqual(json.loads(response.stdout)["sha256"], hashlib.sha256(data).hexdigest())
        self.assertNotIn(data, response.stdout + response.stderr)
        maximum = b"\x01" * mcp_client.MAX_TEXT_BYTES
        response = self.invoke("hash", maximum)
        self.assertEqual(response.returncode, 0, response.stderr)
        self.assertEqual(json.loads(response.stdout)["sha256"], hashlib.sha256(maximum).hexdigest())

    def test_input_is_validated_before_launch(self):
        with patch.object(mcp_client, "verified_runtime") as runtime:
            for action, raw in (("shell", b"public test"), ("hash", b""), ("hash", b"x" * 4097),
                                ("hash", b"\xff")):
                with self.assertRaises(ValueError):
                    mcp_client.run(action, raw)
        runtime.assert_not_called()

    def test_registry_mismatch_does_not_dispatch_tool(self):
        process = Mock()
        process.poll.return_value = 0
        process.stdin.fileno.return_value = 5
        context = Mock()
        context.__enter__ = Mock(return_value=process)
        context.__exit__ = Mock(return_value=False)
        responses = [
            {"protocolVersion": mcp_client.PROTOCOL, "capabilities": {"tools": {}},
             "serverInfo": {"name": "omega-local-demo", "version": "0.1.0"}},
            None,
            {"tools": [{"name": "unapproved_example", "inputSchema": mcp_client.TOOL_SCHEMA}]},
        ]
        with (patch.object(mcp_client.subprocess, "Popen", return_value=context) as spawn,
              patch.object(mcp_client.os, "set_blocking"),
              patch.object(mcp_client, "_exchange", side_effect=responses) as exchange):
            with self.assertRaisesRegex(mcp_client.ProtocolError, "araç kaydı"):
                mcp_client.run("hash", b"public fixture")
        self.assertEqual(spawn.call_args.kwargs["env"], {})
        self.assertEqual([call.args[2] for call in exchange.call_args_list],
                         ["initialize", "notifications/initialized", "tools/list"])

    def test_no_tool_use_on_protocol_mismatch(self):
        with patch.object(mcp_client, "_exchange", return_value={"protocolVersion": "other"}) as exchange:
            with self.assertRaises(mcp_client.ProtocolError):
                mcp_client._inspect(Mock(), time.monotonic() + 5)
        self.assertEqual(exchange.call_count, 1)

    def test_duplicate_frame_wrong_id_and_limit_fail_closed(self):
        deadline = time.monotonic() + 5
        process = Mock()
        frames = (
            b'{"jsonrpc":"2.0","id":1,"id":2,"result":{}}\n',
            b'{"jsonrpc":"2.0","id":2,"result":{}}\n',
            b'{"jsonrpc":"2.0","id":true,"result":{}}\n',
            b"x" * (mcp_client.MAX_FRAME_BYTES + 1),
        )
        for frame in frames:
            with (
                self.subTest(length=len(frame)),
                patch.object(mcp_client.select, "select", side_effect=[
                    ([], [process.stdin], []), ([process.stdout], [], []),
                ]),
                patch.object(mcp_client.os, "write", side_effect=lambda _fd, data: len(data)),
                patch.object(mcp_client.os, "read", return_value=frame),
            ):
                with self.assertRaises(mcp_client.ProtocolError):
                    mcp_client._exchange(process, deadline, "tools/list", {}, 1)

    def test_write_timeout_is_bounded(self):
        with patch.object(mcp_client.select, "select", return_value=([], [], [])):
            with self.assertRaises(TimeoutError):
                mcp_client._exchange(Mock(), time.monotonic() + 5, "tools/list", {}, 1)
