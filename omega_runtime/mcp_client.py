"""Bounded stdio MCP client for the verified V34 fixture server."""

import argparse
import hashlib
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from omega_runtime.runtime_source import verified_runtime

SERVER_ID = "omega-local-v34"
PROTOCOL = "2025-03-26"
TOOL = "sha256_text"
MAX_TEXT_BYTES = 4096
MAX_FRAME_BYTES = 32 * 1024
SESSION_SECONDS = 5.0
TOOL_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string", "maxLength": 4096}},
    "required": ["text"],
    "additionalProperties": False,
}


class ProtocolError(ValueError):
    pass


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("Yinelenen MCP alanı")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ProtocolError("Geçersiz MCP sayısı")


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("MCP oturum süresi doldu")
    return remaining


def _exchange(process, deadline, method, params, identifier=None):
    request = {"jsonrpc": "2.0", "method": method, "params": params}
    if identifier is not None:
        request["id"] = identifier
    data = memoryview(json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
    if len(data) > MAX_FRAME_BYTES:
        raise ProtocolError("MCP istek sınırı aşıldı")
    while data:
        _, writable, _ = select.select([], [process.stdin], [], _remaining(deadline))
        if not writable:
            raise TimeoutError("MCP oturum süresi doldu")
        data = data[os.write(process.stdin.fileno(), data[:4096]):]

    if identifier is None:
        return None
    frame = bytearray()
    while not frame.endswith(b"\n"):
        readable, _, _ = select.select([process.stdout], [], [], _remaining(deadline))
        if not readable:
            raise TimeoutError("MCP oturum süresi doldu")
        block = os.read(process.stdout.fileno(), min(4096, MAX_FRAME_BYTES + 1 - len(frame)))
        if not block:
            raise ProtocolError("MCP yanıtı tamamlanmadı")
        frame.extend(block)
        if len(frame) > MAX_FRAME_BYTES or b"\n" in frame[:-1]:
            raise ProtocolError("Geçersiz MCP yanıt sınırı")
    response = json.loads(frame.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    if (not isinstance(response, dict) or set(response) != {"jsonrpc", "id", "result"}
            or response["jsonrpc"] != "2.0" or type(response["id"]) is not int
            or response["id"] != identifier or not isinstance(response["result"], dict)):
        raise ProtocolError("MCP yanıtı beklenen sözleşmeye uymuyor")
    return response["result"]


def _inspect(process, deadline):
    initialized = _exchange(process, deadline, "initialize", {
        "protocolVersion": PROTOCOL, "capabilities": {},
        "clientInfo": {"name": "omega-local-mcp-client", "version": "1.0"},
    }, 1)
    if (initialized.get("protocolVersion") != PROTOCOL
            or initialized.get("serverInfo") != {"name": "omega-local-demo", "version": "0.1.0"}
            or initialized.get("capabilities") != {"tools": {}}):
        raise ProtocolError("MCP sunucusu beklenen kimliği sunmadı")
    _exchange(process, deadline, "notifications/initialized", {})
    listed = _exchange(process, deadline, "tools/list", {}, 2)
    tools = listed.get("tools")
    if (set(listed) != {"tools"} or not isinstance(tools, list) or len(tools) != 1
            or not isinstance(tools[0], dict) or tools[0].get("name") != TOOL
            or tools[0].get("inputSchema") != TOOL_SCHEMA):
        raise ProtocolError("MCP araç kaydı eşleşmiyor")


def run(action, raw=None):
    if action not in ("list", "hash"):
        raise ValueError("Bilinmeyen MCP işlemi")
    if action == "hash":
        if type(raw) is not bytes or not 1 <= len(raw) <= MAX_TEXT_BYTES:
            raise ValueError("1–4096 bayt genel UTF-8 test metni gerekli")
        value = raw.decode("utf-8")

    runtime = verified_runtime(ROOT)
    with subprocess.Popen(
        [sys.executable, "-I", "-B", str(runtime / "omega_mcp_local.py")],
        env={}, cwd=runtime, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, bufsize=0,
    ) as process:
        deadline = time.monotonic() + SESSION_SECONDS
        os.set_blocking(process.stdin.fileno(), False)
        try:
            _inspect(process, deadline)
            report = {"server": SERVER_ID, "protocol": PROTOCOL, "transport": "stdio"}
            if action == "hash":
                result = _exchange(process, deadline, "tools/call", {
                    "name": TOOL, "arguments": {"text": value},
                }, 3)
                digest = hashlib.sha256(raw).hexdigest()
                if result != {"content": [{"type": "text", "text": digest}]}:
                    raise ProtocolError("MCP bütünlük sonucu doğrulanamadı")
                report.update(tool=TOOL, sha256=digest)
            else:
                report["tools"] = [{
                    "name": TOOL,
                    "access": "read_only",
                    "input_scope": "public_fixture_text",
                    "max_input_bytes": MAX_TEXT_BYTES,
                    "input_schema": TOOL_SCHEMA,
                }]
            process.stdin.close()
            if process.wait(timeout=_remaining(deadline)) or process.stdout.read(1):
                raise ProtocolError("MCP oturumu beklenmedik biçimde sonlandı")
            return report
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "hash"))
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(MAX_TEXT_BYTES + 1) if args.action == "hash" else None
        result = run(args.action, raw)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, subprocess.SubprocessError):
        parser.exit(1, "OMEGA MCP: girdi, kaynak ya da oturum doğrulanamadı.\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
