"""Explicit one-shot registry integration test, never a production gateway."""
import argparse
import json
import os
import sys
from pathlib import Path

from omega_mvi.integrations.registry import ConnectorSpec, OmegaIntegrationRegistry

CONNECTOR = 'chrome_devtools_mcp'
SCOPE = 'browser:diagnostics_isolated'
TOOLS = ('list_pages', 'take_snapshot', 'list_console_messages', 'list_network_requests')
CHECKS = frozenset(('initialize', 'version_match', 'required_tools', 'restricted_tools_absent', *TOOLS))


def run_registered_diagnostics(owner_approved, runner):
    """Trusted in-process runner only; no user-controlled command or URL."""
    registry = OmegaIntegrationRegistry()
    result = {}

    def health():
        receipt = runner()
        if not isinstance(receipt, dict):
            return False
        checks = receipt.get('checks')
        server = receipt.get('server_info')
        if not (receipt.get('status') == 'PASS' and receipt.get('fixture') is False
                and receipt.get('version_requested') == '1.16.0'
                and isinstance(server, dict) and server.get('name') == 'chrome_devtools'
                and server.get('version') == '1.16.0'
                and isinstance(checks, dict) and set(checks) == CHECKS
                and all(v is True for v in checks.values())
                and receipt.get('executed_tools') == list(TOOLS)):
            return False
        result.update(receipt)
        return True

    registry.register(ConnectorSpec(CONNECTOR, 'Chrome DevTools MCP', 'browser_diagnostics',
                                   (SCOPE,), None, True), health)
    receipt = registry.execute_with_policy(CONNECTOR, SCOPE, owner_approved, lambda: dict(result))
    receipt['registry_audit'] = [list(event) for event in registry.audit_log]
    receipt['registry_mode'] = 'isolated_acceptance_only'
    receipt['production_acceptance'] = False
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Explicit opt-in to isolated CI probe; not production approval')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    if not args.live:
        parser.error('Explicit --live is required')
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        parser.error('Run as a regular user with Chrome sandbox enabled')
    if not sys.platform.startswith(('linux', 'darwin')):
        parser.error('This runner supports Linux/macOS')
    from tools.omega_chrome_mcp.smoke import probe, VERSION, FLAGS
    try:
        receipt = run_registered_diagnostics(True, lambda: probe(
            ['npx', '--yes', 'chrome-devtools-mcp@' + VERSION, *FLAGS], timeout=45))
    except PermissionError:
        receipt = {'status': 'FAIL', 'registry_mode': 'isolated_acceptance_only',
                   'production_acceptance': False, 'error': 'Registry authorization or live verification failed'}
    Path(args.output).write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))
    return 0 if receipt['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
