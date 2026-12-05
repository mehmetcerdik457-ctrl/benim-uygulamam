#!/usr/bin/env python3
"""MEHMET AI backend P1.

Public browser traffic should reach this service through the PWA runtime proxy.
Provider secrets stay server-side in environment variables.
"""
from __future__ import annotations

import json
import os
import time
import uuid
import urllib.error
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import owner_auth_v1
import provider_registry
import local_metrics
import urllib.parse

VERSION = "0.1.0"
OPENAI_URL = "https://api.openai.com/v1/responses"
OPENAI_MODELS_URL = "https://api.openai.com/v1/models"
DEFAULT_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.6-luna").strip()
ALLOWED_MODELS = tuple(
    x.strip()
    for x in os.getenv(
        "OPENAI_ALLOWED_MODELS",
        "gpt-5.6-luna,gpt-5.6-terra,gpt-5.6-sol",
    ).split(",")
    if x.strip()
)
MAX_BODY_BYTES = int(os.getenv("MAX_BODY_BYTES", "65536"))
MAX_UPSTREAM_BYTES = 1024 * 1024
MAX_MESSAGE_CHARS = int(os.getenv("MAX_MESSAGE_CHARS", "32000"))
MAX_OUTPUT_TOKENS = int(os.getenv("MAX_OUTPUT_TOKENS", "2048"))
UPSTREAM_TIMEOUT_SECONDS = float(os.getenv("UPSTREAM_TIMEOUT_SECONDS", "45"))
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "20"))

_rate_buckets: dict[str, deque[float]] = defaultdict(deque)
_provider_registry = provider_registry.ProviderRegistry()


def configured() -> bool:
    return bool(provider_registry.openai_key())


def json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def client_key(headers: Any, peer_ip: str) -> str:
    # No verified reverse-proxy trust policy: use the transport peer only.
    return peer_ip


def rate_allowed(key: str, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    bucket = _rate_buckets[key]
    cutoff = now - 60.0
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= RATE_LIMIT_PER_MINUTE:
        return False
    bucket.append(now)
    return True


def extract_response_text(data: dict[str, Any]) -> str:
    direct = data.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()

    chunks: list[str] = []
    for item in data.get("output") or []:
        if not isinstance(item, dict):
            continue
        for content in item.get("content") or []:
            if not isinstance(content, dict):
                continue
            if content.get("type") in {"output_text", "text"}:
                value = content.get("text")
                if isinstance(value, str) and value.strip():
                    chunks.append(value.strip())
    return "\n".join(chunks).strip()


def build_input(message: str, attachments: list[dict[str, Any]]) -> str:
    if not attachments:
        return message
    safe = []
    for item in attachments[:20]:
        if not isinstance(item, dict):
            continue
        safe.append(
            {
                "name": str(item.get("name", ""))[:256],
                "type": str(item.get("type", ""))[:128],
                "size": item.get("size"),
                "sha256": str(item.get("sha256", ""))[:128],
                "source": str(item.get("source", ""))[:64],
            }
        )
    if not safe:
        return message
    return (
        message
        + "\n\n[Attachment metadata only; file contents are not present]\n"
        + json.dumps(safe, ensure_ascii=False, separators=(",", ":"))
    )



def _read_provider_object(response):
    raw = response.read(MAX_UPSTREAM_BYTES + 1)
    if len(raw) > MAX_UPSTREAM_BYTES:
        raise RuntimeError("UPSTREAM_RESPONSE_TOO_LARGE")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise RuntimeError("UPSTREAM_INVALID_RESPONSE")
    return value


def fetch_openai_model_ids() -> set[str]:
    """Fetch the account-visible model IDs from OpenAI; never expose provider response bodies."""
    api_key = provider_registry.openai_key()
    if not api_key:
        raise RuntimeError("PROVIDER_NOT_CONFIGURED")

    req = urllib.request.Request(
        OPENAI_MODELS_URL,
        method="GET",
        headers={
            "Authorization": f"Bearer {api_key}",
            "User-Agent": f"mehmet-ai-backend/{VERSION}",
        },
    )
    with urllib.request.urlopen(req, timeout=min(UPSTREAM_TIMEOUT_SECONDS, 10.0)) as response:
        payload = _read_provider_object(response)

    rows = payload.get("data")
    if not isinstance(rows, list):
        raise ValueError("INVALID_MODEL_LIST_RESPONSE")
    return {
        row["id"]
        for row in rows
        if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"]
    }


def call_openai(message: str, attachments: list[dict[str, Any]]) -> tuple[str, str]:
    api_key = provider_registry.openai_key()
    if not api_key:
        raise RuntimeError("PROVIDER_NOT_CONFIGURED")

    model = DEFAULT_MODEL if DEFAULT_MODEL in ALLOWED_MODELS else ALLOWED_MODELS[0]
    payload = {
        "model": model,
        "input": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": build_input(message, attachments),
                    }
                ],
            }
        ],
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "store": False,
    }
    req = urllib.request.Request(
        OPENAI_URL,
        data=json_bytes(payload),
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": f"mehmet-ai-backend/{VERSION}",
        },
    )
    with urllib.request.urlopen(req, timeout=UPSTREAM_TIMEOUT_SECONDS) as response:
        data = _read_provider_object(response)
    text = extract_response_text(data)
    if not text:
        raise RuntimeError("EMPTY_PROVIDER_RESPONSE")
    return text, model



class ExternalDenied(ValueError):
    def __init__(self, status, code):
        self.status, self.code = status, code

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def _external_json(req):
    # Fixed endpoints only, no redirect carrying a credential or query elsewhere.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(req, timeout=15) as response:
        return _read_provider_object(response)

def _openai_config():
    return provider_registry.openai_key(), DEFAULT_MODEL, ALLOWED_MODELS


def connector_status(*, include_metrics=False):
    return _provider_registry.describe(
        openai_model=DEFAULT_MODEL, openai_allowlist=ALLOWED_MODELS, include_metrics=include_metrics,
    )


def _owner_local(message, attachments, model):
    if attachments:
        raise ExternalDenied(400, "LOCAL_ATTACHMENTS_DENIED")
    if model is None:
        raise ExternalDenied(503, "LOCAL_MODEL_NOT_CONFIGURED")
    body = {"model":model,"stream":False,
            "messages":[{"role":"user","content":message}],
            "options":{"num_predict":1024}}
    req = urllib.request.Request("http://127.0.0.1:11434/api/chat",
              data=json_bytes(body), method="POST",
              headers={"Content-Type":"application/json"})
    with _provider_registry.request("local", (model,), "chat"):
        data = _external_json(req)
        answer = data["message"]["content"]
        if data.get("done") is not True or not isinstance(answer,str) or not answer.strip():
            raise RuntimeError("UPSTREAM_INVALID_RESPONSE")
    return {"provider":"local","model":model,"text":answer.strip()}

def _owner_external(payload, message, attachments):
    provider = payload.get("provider")
    local = provider_registry.local_model()
    if provider == "local" or (provider == "auto" and local is not None):
        # A selected local request never falls back to a remote service.
        return _owner_local(message, attachments, local)
    if not isinstance(provider, str) or (provider not in provider_registry.SIGNED_MODELS and provider not in ("auto", "research")):
        raise ExternalDenied(409, "PROVIDER_DENIED")
    if payload.get("allow_external") is not True:
        raise ExternalDenied(403, "EXTERNAL_CONSENT_REQUIRED")
    if attachments:
        raise ExternalDenied(400, "EXTERNAL_ATTACHMENTS_DENIED")
    if provider == "research":
        if payload.get("public_query") is not True:
            raise ExternalDenied(403, "PUBLIC_QUERY_REQUIRED")
        if not provider_registry.research_enabled():
            raise ExternalDenied(503, "RESEARCH_NOT_CONFIGURED")
        if len(message) > 300:
            raise ExternalDenied(400, "QUERY_TOO_LONG")
        params = urllib.parse.urlencode({"action":"query","list":"search","srsearch":message,
                    "srlimit":5,"srprop":"","format":"json","formatversion":2})
        req = urllib.request.Request("https://en.wikipedia.org/w/api.php?" + params,
                  headers={"User-Agent":"OMEGA-Candidate/1.0 (public encyclopedia search)"})
        with _provider_registry.request("research", (), "search"):
            data = _external_json(req)
            rows = data["query"]["search"]
            if not isinstance(rows, list):
                raise RuntimeError("UPSTREAM_INVALID_RESPONSE")
            sources = []
            for row in rows[:5]:
                page = row["pageid"]
                title = row["title"]
                if type(page) is not int or page <= 0 or not isinstance(title,str) or not title.strip():
                    raise RuntimeError("UPSTREAM_INVALID_RESPONSE")
                sources.append({"title":title[:300],"url":"https://en.wikipedia.org/?curid=" + str(page)})
        return {"provider":"research","sources":sources,"source_scope":"public_search_results",
                "text":"Kaynak araması tamamlandı. Sonuçlar bağımsız doğrulanmış bilgi değildir."}
    if provider == "auto":
        # Select before sending; never send the same message to another provider on error.
        provider, cfg = provider_registry.select_external()
    else:
        cfg = provider_registry.external_config(provider)
    if cfg is None:
        raise ExternalDenied(503, "PROVIDER_NOT_CONFIGURED")
    key, model = cfg
    if provider == "gemini":
        url = "https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent"
        headers = {"x-goog-api-key":key}
        body = {"contents":[{"parts":[{"text":message}]}],
                "generationConfig":{"maxOutputTokens":1024}}
    elif provider == "deepseek":
        url = "https://api.deepseek.com/chat/completions"
        headers = {"Authorization": "Bearer " + key}
        body = {"model": model, "max_tokens": 1024, "stream": False,
                "messages": [{"role": "user", "content": message}]}
    else:
        url = "https://api.anthropic.com/v1/messages"
        headers = {"x-api-key":key,"anthropic-version":"2026-10-21"}
        body = {"model":model,"max_tokens":1024,"messages":[{"role":"user","content":message}]}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                  headers={**headers,"Content-Type":"application/json"})
    with _provider_registry.request(provider, cfg, "chat"):
        data = _external_json(req)
        if provider == "gemini":
            parts = data["candidates"][0]["content"]["parts"]
            chunks = [p["text"] for p in parts if isinstance(p.get("text"),str) and not p.get("thought")]
        elif provider == "deepseek":
            # Never return reasoning_content or upstream diagnostics to the caller.
            content = data["choices"][0]["message"].get("content")
            chunks = [content] if isinstance(content, str) else []
        else:
            chunks = [p["text"] for p in data["content"] if p.get("type") == "text" and isinstance(p.get("text"),str)]
        answer = "\n".join(chunks).strip()
        if not answer:
            raise RuntimeError("UPSTREAM_EMPTY_RESPONSE")
    return {"provider":provider,"model":model,"text":answer}

class Handler(BaseHTTPRequestHandler):
    server_version = "MEHMET-AI-Backend/" + VERSION

    def _send(self, status: int, payload: dict[str, Any], request_id: str | None = None) -> None:
        body = json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if request_id:
            self.send_header("X-Request-ID", request_id)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length")
        try:
            length = int(raw_len or "0")
        except ValueError as exc:
            raise ValueError("INVALID_CONTENT_LENGTH") from exc
        if length <= 0:
            raise ValueError("EMPTY_BODY")
        if length > MAX_BODY_BYTES:
            raise OverflowError("BODY_TOO_LARGE")
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("INVALID_JSON") from exc
        if not isinstance(value, dict):
            raise ValueError("JSON_OBJECT_REQUIRED")
        return value

    def _owner_chat_v1(self, request_id: str) -> None:
        """Private, dual-signed Owner -> backend contract; no implicit enrollment."""
        if self.path != owner_auth_v1.PATH or self.headers.get("Transfer-Encoding") is not None or len(self.headers.get_all("Content-Length", [])) != 1:
            self._send(400, {"error": "INVALID_REQUEST_FRAMING", "request_id": request_id}, request_id)
            return
        try:
            self.connection.settimeout(10)
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY_BYTES:
                self._send(413, {"error": "BODY_SIZE_DENIED", "request_id": request_id}, request_id)
                return
            raw = self.rfile.read(length)
            if len(raw) != length:
                self._send(400, {"error": "INVALID_BODY", "request_id": request_id}, request_id)
                return
        except (TypeError, ValueError, TimeoutError):
            self._send(400, {"error": "INVALID_BODY", "request_id": request_id}, request_id)
            return

        authorized, error = owner_auth_v1.authorize(self.headers, raw, method=self.command, path=self.path)
        if not authorized:
            code = 503 if error in {"OWNER_IDENTITY_NOT_PROVISIONED", "OWNER_AUTH_STORE_UNAVAILABLE"} else 403
            self._send(code, {"error": error, "request_id": request_id}, request_id)
            return
        if not rate_allowed("owner:" + self.headers.get("X-Omega-Device-Id", "")):
            self._send(429, {"error": "RATE_LIMITED", "request_id": request_id}, request_id)
            return
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, ValueError):
            payload = None
        if not isinstance(payload, dict):
            self._send(400, {"error": "INVALID_JSON", "request_id": request_id}, request_id)
            return
        message = payload.get("message")
        if not isinstance(message, str) or not 0 < len(message.strip()) <= MAX_MESSAGE_CHARS:
            self._send(400, {"error": "MESSAGE_DENIED", "request_id": request_id}, request_id)
            return
        attachments = payload.get("attachments", [])
        if not isinstance(attachments, list):
            self._send(400, {"error": "ATTACHMENTS_DENIED", "request_id": request_id}, request_id)
            return
        if payload.get("provider", "openai") != "openai":
            try:
                result = _owner_external(payload, message.strip(), attachments)
            except ExternalDenied as exc:
                self._send(exc.status, {"error":exc.code,"request_id":request_id}, request_id)
                return
            except provider_registry.ProviderBusy:
                self._send(429, {"error": "PROVIDER_BUSY", "request_id": request_id}, request_id)
                return
            except Exception:
                self._send(502, {"error":"UPSTREAM_PROVIDER_ERROR","request_id":request_id}, request_id)
                return
            self._send(200, {**result,"request_id":request_id,"contract":"OMEGA-OWNER-API-V1"}, request_id)
            return
        if payload.get("allow_external") is not True:
            self._send(403, {"error": "EXTERNAL_CONSENT_REQUIRED", "request_id": request_id}, request_id)
            return
        if not configured():
            self._send(503, {"error": "PROVIDER_NOT_CONFIGURED", "request_id": request_id}, request_id)
            return
        try:
            with _provider_registry.request("openai", _openai_config(), "chat"):
                text, model = call_openai(message.strip(), attachments)
        except provider_registry.ProviderBusy:
            self._send(429, {"error": "PROVIDER_BUSY", "request_id": request_id}, request_id)
            return
        except urllib.error.HTTPError as exc:
            self._send(502, {"error": "UPSTREAM_PROVIDER_ERROR", "upstream_status": exc.code, "request_id": request_id}, request_id)
            return
        except (urllib.error.URLError, TimeoutError):
            self._send(504, {"error": "UPSTREAM_TIMEOUT", "request_id": request_id}, request_id)
            return
        except Exception as exc:
            print(f"OWNER_PROVIDER_ERROR request_id={request_id} code=UPSTREAM_PROVIDER_ERROR", flush=True)
            self._send(502, {"error": "UPSTREAM_PROVIDER_ERROR", "request_id": request_id}, request_id)
            return
        self._send(200, {"text": text, "model": model, "provider": "openai",
                         "request_id": request_id, "contract": "OMEGA-OWNER-API-V1"}, request_id)

    def _local_operator_request(self, path):
        allowed_hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        forwarded = ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Port",
                     "X-Forwarded-Proto", "X-Real-IP", "Via")
        hosts = self.headers.get_all("Host", [])
        return (self.path == path and self.client_address[0] == "127.0.0.1"
                and len(hosts) == 1 and hosts[0] in allowed_hosts
                and all(name not in self.headers for name in forwarded))

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == local_metrics.PATH:
            if self.server.server_address[0] != "127.0.0.1" or not self._local_operator_request(path):
                self._send(403, {"error": "LOCAL_CONSOLE_ONLY"})
                return
            body = local_metrics.render(connector_status(include_metrics=True))
            self.send_response(200)
            self.send_header("Content-Type", local_metrics.CONTENT_TYPE)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/local/connectors":
            if not self._local_operator_request(path):
                self._send(403, {"error": "LOCAL_CONSOLE_ONLY"})
                return
            self._send(200, {"schema": "omega.connectors.v1", "providers": connector_status()})
            return
        if path == "/omega-console":
            # Local operator view only; never expose it through a public proxy.
            if not self._local_operator_request(path):
                self._send(403, {"error": "LOCAL_CONSOLE_ONLY"})
                return
            try:
                import web_console
                page = web_console.render(self.server.server_port, self)
                csp = web_console.content_policy(page)
            except Exception:
                self._send(503, {"error": "CONSOLE_EVIDENCE_UNAVAILABLE"})
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", csp)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            return
        if path == "/api/health":
            self._send(
                200,
                {
                    "status": "PASS",
                    "version": VERSION,
                    "provider_configured": configured(),
                    "default_model": DEFAULT_MODEL,
                },
            )
            return

        if path == "/api/providers":
            self._send(
                200,
                {
                    "providers": [
                        {
                            "id": "openai",
                            "label": "OpenAI",
                            "model": DEFAULT_MODEL,
                            "configured": configured(),
                        }
                    ],
                    "research_configured": False,
                },
            )
            return

        if path == "/api/models":
            if not configured():
                self._send(503, {"error": "PROVIDER_NOT_CONFIGURED"})
                return
            try:
                with _provider_registry.request("openai", _openai_config(), "models"):
                    live_ids = fetch_openai_model_ids()
            except provider_registry.ProviderBusy:
                self._send(429, {"error": "PROVIDER_BUSY"})
                return
            except urllib.error.HTTPError as exc:
                self._send(502, {"error": "MODEL_LIST_UPSTREAM_ERROR", "upstream_status": exc.code})
                return
            except (urllib.error.URLError, TimeoutError):
                self._send(504, {"error": "MODEL_LIST_TIMEOUT"})
                return
            except (ValueError, RuntimeError):
                self._send(502, {"error": "MODEL_LIST_UNAVAILABLE"})
                return

            allowed_live = sorted(set(ALLOWED_MODELS) & live_ids)
            self._send(
                200,
                {
                    "default": DEFAULT_MODEL if DEFAULT_MODEL in allowed_live else None,
                    "allowed": allowed_live,
                    "unavailable_allowed": sorted(set(ALLOWED_MODELS) - live_ids),
                },
            )
            return

        if path == "/api/vault/status":
            self._send(
                200,
                {
                    "status": "PASS",
                    "backend": "railway-env",
                    "configured_secret_count": 1 if configured() else 0,
                },
            )
            return

        if path == "/api/owner/status":
            self._send(
                200,
                {
                    "owner": {
                        "OWNER_ID": "UNPROVISIONED",
                        "AUTH_LEVEL": "UNPROVISIONED",
                        "AUTH_METHOD": "UNPROVISIONED",
                    },
                    "runtime": "P1_BACKEND_ONLY",
                },
            )
            return

        self._send(404, {"error": "NOT_FOUND"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        request_id = str(uuid.uuid4())

        if path == owner_auth_v1.PATH:
            self._owner_chat_v1(request_id)
            return

        if path == "/api/research":
            self._send(
                501,
                {
                    "error": "RESEARCH_PROVIDER_UNCONFIGURED",
                    "message": "Research provider is not configured yet.",
                    "request_id": request_id,
                },
                request_id,
            )
            return

        if path != "/api/chat":
            self._send(404, {"error": "NOT_FOUND", "request_id": request_id}, request_id)
            return

        key = client_key(self.headers, self.client_address[0])
        if not rate_allowed(key):
            self._send(
                429,
                {
                    "error": "RATE_LIMITED",
                    "message": "Too many requests.",
                    "request_id": request_id,
                },
                request_id,
            )
            return

        try:
            body = self._read_json()
        except OverflowError:
            self._send(413, {"error": "BODY_TOO_LARGE", "request_id": request_id}, request_id)
            return
        except ValueError as exc:
            self._send(400, {"error": str(exc), "request_id": request_id}, request_id)
            return

        provider = body.get("provider")
        if provider not in (None, "", "openai"):
            self._send(
                409,
                {
                    "error": "PROVIDER_NOT_CONFIGURED",
                    "message": "Requested provider is not configured.",
                    "request_id": request_id,
                },
                request_id,
            )
            return

        if not configured():
            self._send(
                503,
                {
                    "error": "PROVIDER_NOT_CONFIGURED",
                    "message": "OpenAI provider is not configured.",
                    "request_id": request_id,
                },
                request_id,
            )
            return

        message = body.get("message")
        if not isinstance(message, str) or not message.strip():
            self._send(400, {"error": "MESSAGE_REQUIRED", "request_id": request_id}, request_id)
            return
        message = message.strip()
        if len(message) > MAX_MESSAGE_CHARS:
            self._send(413, {"error": "MESSAGE_TOO_LARGE", "request_id": request_id}, request_id)
            return

        attachments = body.get("attachments", [])
        if attachments is None:
            attachments = []
        if not isinstance(attachments, list):
            self._send(400, {"error": "ATTACHMENTS_MUST_BE_ARRAY", "request_id": request_id}, request_id)
            return

        try:
            with _provider_registry.request("openai", _openai_config(), "chat"):
                reply, model = call_openai(message, attachments)
        except provider_registry.ProviderBusy:
            self._send(429, {"error": "PROVIDER_BUSY", "request_id": request_id}, request_id)
            return
        except urllib.error.HTTPError as exc:
            print(f"UPSTREAM_HTTP_ERROR request_id={request_id} status={exc.code}", flush=True)
            self._send(
                502,
                {
                    "error": "UPSTREAM_PROVIDER_ERROR",
                    "upstream_status": exc.code,
                    "request_id": request_id,
                },
                request_id,
            )
            return
        except (urllib.error.URLError, TimeoutError) as exc:
            print(f"UPSTREAM_NETWORK_ERROR request_id={request_id} type={type(exc).__name__}", flush=True)
            self._send(504, {"error": "UPSTREAM_TIMEOUT", "request_id": request_id}, request_id)
            return
        except Exception as exc:
            # Exception text may contain provider or credential details.
            print(f"CHAT_ERROR request_id={request_id} code=UPSTREAM_PROVIDER_ERROR", flush=True)
            self._send(502, {"error": "UPSTREAM_PROVIDER_ERROR", "request_id": request_id}, request_id)
            return

        self._send(
            200,
            {
                "text": reply,
                "provider": "openai",
                "model": model,
                "request_id": request_id,
            },
            request_id,
        )

    def log_message(self, fmt: str, *args: Any) -> None:
        if getattr(self, "path", "").split("?", 1)[0] == local_metrics.PATH:
            return
        print("HTTP " + (fmt % args), flush=True)


def main() -> None:
    port = int(os.getenv("PORT", "8080"))
    bind = os.getenv("OMEGA_BACKEND_BIND", "0.0.0.0")
    if bind not in ("0.0.0.0", "127.0.0.1"):
        raise SystemExit("OMEGA_BACKEND_BIND must be 0.0.0.0 or 127.0.0.1")
    print(
        json.dumps(
            {
                "event": "backend_start",
                "version": VERSION,
                "port": port,
                "provider_configured": configured(),
                "model": DEFAULT_MODEL,
            },
            separators=(",", ":"),
        ),
        flush=True,
    )
    ThreadingHTTPServer((bind, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
