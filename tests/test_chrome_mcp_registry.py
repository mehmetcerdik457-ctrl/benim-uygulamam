"""The default catalog must not mistake CI evidence for live authorization."""
import unittest
from omega_mvi.integrations.registry import build_default_omega_registry, ConnectorStatus

CONNECTOR = "chrome_devtools_mcp"
SCOPE = "browser:diagnostics_isolated"


class ChromeRegistryTests(unittest.TestCase):
    def test_catalog_is_unverified_and_approval_gated(self):
        registry = build_default_omega_registry()
        entries = [x for x in registry.get_catalog_snapshot() if x['connector_id'] == CONNECTOR]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]['status'], ConnectorStatus.UNVERIFIED.value)
        self.assertEqual(entries[0]['allowed_scopes'], [SCOPE])
        self.assertIs(entries[0]['requires_owner_approval'], True)

    def test_no_approval_no_dispatch(self):
        registry = build_default_omega_registry()
        with self.assertRaisesRegex(PermissionError, 'Owner approval required'):
            registry.execute_with_policy(CONNECTOR, SCOPE, False, lambda: self.fail('dispatch'))

    def test_approval_without_live_probe_still_denied(self):
        registry = build_default_omega_registry()
        with self.assertRaisesRegex(PermissionError, 'Connector health not verified'):
            registry.execute_with_policy(CONNECTOR, SCOPE, True, lambda: self.fail('dispatch'))

    def test_navigation_scope_denied_even_with_approval(self):
        registry = build_default_omega_registry()
        with self.assertRaisesRegex(PermissionError, 'Scope denied'):
            registry.execute_with_policy(CONNECTOR, 'browser:navigate', True, lambda: self.fail('dispatch'))


if __name__ == '__main__':
    unittest.main()
