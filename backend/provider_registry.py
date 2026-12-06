"""Configuration and recent observations for the backend's fixed provider routes."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
LOCAL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}(?::[A-Za-z0-9][A-Za-z0-9_.-]{0,31})?")
CLOUD_TAG = re.compile(r"(?:^|[-:.])cloud(?:$|[-:.])", re.IGNORECASE)
SIGNED_PROVIDER_ENV = "OMEGA_EXTERNAL_PROVIDERS"
UPSTREAM_OBSERVATION_SECONDS = 300
REQUEST_OUTCOMES = ("SUCCEEDED", "FAILED", "BUSY")


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    scope: str
    credential_ref: str | None
    authorization: str
    max_in_flight: int = 2


PROVIDERS = (
    Provider("openai", "OpenAI", "external_model", "OPENAI_API_KEY", "openai_route_contract"),
    Provider("gemini", "Gemini", "external_model", "GEMINI_API_KEY", "signed_external_consent"),
    Provider("anthropic", "Claude", "external_model", "ANTHROPIC_API_KEY", "signed_external_consent"),
    Provider("deepseek", "DeepSeek", "external_model", "DEEPSEEK_API_KEY", "signed_external_consent"),
    Provider("grok", "Grok", "external_model", "XAI_API_KEY", "signed_external_consent"),
    Provider("local", "Yerel LLM (Ollama)", "loopback_model", None, "signed_owner_device"),
    Provider("research", "Açık kaynak araması", "public_search", None, "signed_public_query_consent"),
)
BY_ID = {provider.id: provider for provider in PROVIDERS}
SIGNED_MODELS = frozenset(provider.id for provider in PROVIDERS
                          if provider.authorization == "signed_external_consent")


@dataclass(frozen=True)
class Observation:
    configuration_stamp: bytes
    completed_at: float
    operation: str
    status: str


class ProviderBusy(RuntimeError):
    pass


def openai_key():
    return os.getenv(BY_ID["openai"].credential_ref, "").strip()


def external_config(provider):
    if not isinstance(provider, str) or provider not in SIGNED_MODELS:
        return None
    if provider not in os.getenv(SIGNED_PROVIDER_ENV, "").split(","):
        return None
    key = os.getenv(BY_ID[provider].credential_ref, "").strip()
    model = os.getenv(provider.upper() + "_MODEL", "").strip()
    return (key, model) if key and MODEL_ID.fullmatch(model) else None


def local_model():
    if os.getenv("OMEGA_LOCAL_ENABLED") != "true":
        return None
    model = os.getenv("OMEGA_LOCAL_MODEL", "").strip()
    return model if LOCAL_ID.fullmatch(model) and not CLOUD_TAG.search(model) else None


def research_enabled():
    return os.getenv("OMEGA_PUBLIC_RESEARCH_ENABLED") == "true"


def select_external():
    for provider in os.getenv("OMEGA_AUTO_ORDER", "").split(","):
        config = external_config(provider)
        if config is not None:
            return provider, config
    return None, None


class ProviderRegistry:
    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self._stamp_key = secrets.token_bytes(32)
        self._lock = threading.Lock()
        self._in_flight = dict.fromkeys(BY_ID, 0)
        self._observations = {}
        self._request_counts = {provider: dict.fromkeys(REQUEST_OUTCOMES, 0) for provider in BY_ID}
        self._request_seconds = dict.fromkeys(BY_ID, 0.0)

    def _stamp(self, config):
        material = json.dumps(config, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        return hmac.digest(self._stamp_key, material, hashlib.sha256)

    @contextmanager
    def request(self, provider, config, operation):
        """Record an actual call, including response validation, without storing inputs."""
        definition = BY_ID[provider]
        stamp = self._stamp(config)
        with self._lock:
            if self._in_flight[provider] >= definition.max_in_flight:
                self._request_counts[provider]["BUSY"] += 1
                raise ProviderBusy()
            self._in_flight[provider] += 1
            started_at = self._clock()
        status = "FAILED"
        try:
            yield
            status = "SUCCEEDED"
        finally:
            with self._lock:
                completed_at = self._clock()
                self._in_flight[provider] -= 1
                self._observations[provider] = Observation(stamp, completed_at, operation, status)
                self._request_counts[provider][status] += 1
                self._request_seconds[provider] += max(0.0, completed_at - started_at)

    def describe(self, *, openai_model, openai_allowlist, include_metrics=False):
        key = openai_key()
        model = local_model()
        configs = {provider: external_config(provider) for provider in SIGNED_MODELS}
        configs.update(
            openai=(key, openai_model, openai_allowlist) if key else None,
            local=(model,) if model is not None else None,
            research=() if research_enabled() else None,
        )
        with self._lock:
            now = self._clock()
            result = []
            for provider in PROVIDERS:
                entry = self._describe(provider, configs[provider.id], now)
                if include_metrics:
                    entry["request_counts"] = self._request_counts[provider.id].copy()
                    entry["request_seconds"] = self._request_seconds[provider.id]
                result.append(entry)
            return result

    def _describe(self, provider, config, now):
        observed = self._observations.get(provider.id)
        outcome = "UNTESTED"
        completed = None
        if (config is not None and observed is not None
                and hmac.compare_digest(self._stamp(config), observed.configuration_stamp)):
            age = max(0, int(now - observed.completed_at))
            if age < UPSTREAM_OBSERVATION_SECONDS:
                outcome = observed.status
                completed = {"operation": observed.operation, "age_seconds": age}
            else:
                outcome = "EXPIRED"
        return {
            "id": provider.id,
            "name": provider.label,
            "scope": provider.scope,
            "configured": config is not None,
            "authorization": provider.authorization,
            "credential_reference": provider.credential_ref,
            "observation": outcome,
            "last_call": completed,
            "in_flight": self._in_flight[provider.id],
            "max_in_flight": provider.max_in_flight,
        }
