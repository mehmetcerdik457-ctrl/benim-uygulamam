"""Local connector catalog; no provider calls or mutation by default.
A registered credential is not evidence of a live connection.
The approval argument is trusted internal context, not an HTTP credential.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from threading import RLock
from typing import Callable, Any


class ConnectorStatus(str, Enum):
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    UNCONFIGURED = "UNCONFIGURED"
    UNVERIFIED = "UNVERIFIED"
    ERROR = "ERROR"


@dataclass(frozen=True)
class ConnectorSpec:
    connector_id: str
    name: str
    category: str
    allowed_scopes: tuple[str, ...]
    env_var_ref: str | None = None
    requires_owner_approval: bool = True


class OmegaIntegrationRegistry:
    def __init__(self):
        self._specs = {}
        self._probes = {}
        self._audit = []
        self._lock = RLock()

    def register(self, spec: ConnectorSpec, probe: Callable[[], bool] | None = None):
        with self._lock:
            if spec.connector_id in self._specs:
                raise ValueError("Duplicate connector")
            self._specs[spec.connector_id] = spec
            if probe is not None:
                self._probes[spec.connector_id] = probe
            self._audit.append((spec.connector_id, "REGISTER", "OK"))

    def check_health(self, connector_id: str) -> ConnectorStatus:
        with self._lock:
            spec = self._specs.get(connector_id)
            probe = self._probes.get(connector_id)
        if spec is None:
            return ConnectorStatus.DISCONNECTED
        if spec.env_var_ref and not os.environ.get(spec.env_var_ref):
            status = ConnectorStatus.UNCONFIGURED
        elif probe is None:
            status = ConnectorStatus.UNVERIFIED
        else:
            try:
                status = ConnectorStatus.CONNECTED if probe() is True else ConnectorStatus.ERROR
            except Exception:
                status = ConnectorStatus.ERROR
        with self._lock:
            self._audit.append((connector_id, "HEALTH", status.value))
        return status

    def execute_with_policy(self, connector_id: str, requested_scope: str,
                            owner_approved: bool, fn: Callable[[], Any]) -> Any:
        with self._lock:
            spec = self._specs.get(connector_id)
            if spec is None or requested_scope not in spec.allowed_scopes:
                self._audit.append((connector_id, "EXECUTE", "DENIED_SCOPE"))
                raise PermissionError("Scope denied")
            if spec.requires_owner_approval and owner_approved is not True:
                self._audit.append((connector_id, "EXECUTE", "DENIED_APPROVAL"))
                raise PermissionError("Owner approval required")
        if self.check_health(connector_id) is not ConnectorStatus.CONNECTED:
            raise PermissionError("Connector health not verified")
        try:
            result = fn()
        except Exception:
            with self._lock:
                self._audit.append((connector_id, "EXECUTE", "ERROR"))
            raise
        with self._lock:
            self._audit.append((connector_id, "EXECUTE", "SUCCESS"))
        return result

    def get_catalog_snapshot(self):
        with self._lock:
            specs = tuple(self._specs.values())
        return [{"connector_id": s.connector_id, "name": s.name,
                 "category": s.category, "allowed_scopes": list(s.allowed_scopes),
                 "requires_owner_approval": s.requires_owner_approval,
                 "status": self.check_health(s.connector_id).value} for s in specs]

    @property
    def audit_log(self):
        with self._lock:
            return tuple(self._audit)


def build_default_omega_registry():
    reg = OmegaIntegrationRegistry()
    reg.register(ConnectorSpec("github_ctrl", "GitHub", "vcs",
                 ("repo:read_metadata", "pr:read_status"), "GITHUB_TOKEN", False))
    reg.register(ConnectorSpec("google_workspace", "Google Workspace", "storage",
                 ("drive:read_allowlisted_metadata",), "GOOGLE_WORKSPACE_CREDENTIALS"))
    reg.register(ConnectorSpec("local_llm_ollama", "Ollama", "ai_inference",
                 ("inference:local_only",), None, False))
    reg.register(ConnectorSpec("postgres_18", "PostgreSQL", "database",
                 ("db:read", "db:append_audit", "db:backup_verify"), "OMEGA_PG_DSN"))
    # Registration is inventory only; a past CI receipt is not a live health probe.
    reg.register(ConnectorSpec("chrome_devtools_mcp", "Chrome DevTools MCP", "browser_diagnostics",
                 ("browser:diagnostics_isolated",), None, True))
    return reg
