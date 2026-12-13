import unittest
from tools.omega_chrome_mcp.registry_acceptance import run_registered_diagnostics

TOOLS = ['list_pages', 'take_snapshot', 'list_console_messages', 'list_network_requests']
CHECKS = ['initialize', 'version_match', 'required_tools', 'restricted_tools_absent', *TOOLS]


def good_receipt():
    return {'status': 'PASS', 'fixture': False, 'version_requested': '1.16.0',
            'server_info': {'name': 'chrome_devtools', 'version': '1.16.0'},
            'checks': dict.fromkeys(CHECKS, True), 'executed_tools': TOOLS.copy()}


class RegistryBridgeTests(unittest.TestCase):
    def test_no_approval_never_runs(self):
        with self.assertRaises(PermissionError):
            run_registered_diagnostics(False, lambda: self.fail('runner called'))

    def test_truthy_string_is_not_approval(self):
        with self.assertRaises(PermissionError):
            run_registered_diagnostics('yes', lambda: self.fail('runner called'))

    def test_success_runs_once_and_records_registry_audit(self):
        calls = []
        def runner():
            calls.append(True)
            return good_receipt()
        receipt = run_registered_diagnostics(True, runner)
        self.assertEqual(calls, [True])
        self.assertEqual(receipt['status'], 'PASS')
        self.assertIn(['chrome_devtools_mcp', 'EXECUTE', 'SUCCESS'], receipt['registry_audit'])
        self.assertFalse(receipt['production_acceptance'])

    def test_fixture_cannot_pass_live_health(self):
        result = good_receipt()
        result['fixture'] = True
        with self.assertRaises(PermissionError):
            run_registered_diagnostics(True, lambda: result)

    def test_missing_check_or_unexpected_tool_fails_closed(self):
        for change in ('check', 'tool'):
            with self.subTest(change=change):
                result = good_receipt()
                if change == 'check':
                    del result['checks']['take_snapshot']
                else:
                    result['executed_tools'].append('navigate_page')
                with self.assertRaises(PermissionError):
                    run_registered_diagnostics(True, lambda: result)

    def test_runner_exception_fails_closed(self):
        def runner():
            raise RuntimeError('fixture secret')
        with self.assertRaisesRegex(PermissionError, 'Connector health not verified'):
            run_registered_diagnostics(True, runner)


if __name__ == '__main__':
    unittest.main()
