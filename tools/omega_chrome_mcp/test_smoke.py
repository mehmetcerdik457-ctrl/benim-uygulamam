import json, sys, unittest
from pathlib import Path
from smoke import probe

if '--fixture' in sys.argv:
    mode=sys.argv[-1]
    for line in sys.stdin:
        m=json.loads(line); method=m['method']
        if 'id' not in m: continue
        if method=='initialize':
            r={'protocolVersion':'unknown' if mode=='wrong_protocol' else '2025-11-25','capabilities':{'tools':{}},'serverInfo':{'name':'fixture','version':'1.16.0' if mode!='wrong_version' else '0.0.0'}}
        elif method=='tools/list':
            r={'tools':[{'name':'list_pages'},{'name':'take_snapshot','inputSchema':{'required':['pageId'] if mode in ('page_id','nonblank') else []}}]+([{'name':'evaluate_script'}] if mode=='unsafe' else [])}
            if mode.startswith('diagnostics'):
                r['tools'] += [{'name':n,'inputSchema':{'required':['pageId']}} for n in ('list_console_messages','list_network_requests')]
                r['tools'].append({'name':'navigate_page'})
        elif method=='tools/call':
            name=m['params']['name']
            if name=='list_pages':
                body='1: https://example.invalid/ [selected]' if mode=='nonblank' else '1: about:blank [selected]'
            elif name in ('list_console_messages','list_network_requests'):
                body='No entries'
                if m['params']['arguments']!={'pageId':1}: raise RuntimeError('wrong diagnostic arguments')
            elif name=='take_snapshot':
                body='fixture snapshot'
            else: raise RuntimeError('unexpected tool call')
            r={'content':[{'type':'text','text':body}],'isError':(mode=='diagnostics_error' and name=='list_network_requests') or mode=='tool_error' or (mode=='snapshot_error' and name=='take_snapshot') or (mode=='page_id' and name=='take_snapshot' and m['params']['arguments']!={'pageId':1})}
        else: raise RuntimeError(method)
        print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':r}),flush=True)
    sys.exit(0)

class SmokeTests(unittest.TestCase):
    def run_fixture(self,mode):
        return probe([sys.executable,"-S",str(Path(__file__).resolve()),'--fixture',mode],timeout=15,fixture=True)
    def test_wrong_protocol(self): self.assertEqual(self.run_fixture('wrong_protocol')['status'],'FAIL')
    def test_success(self): self.assertEqual(self.run_fixture('ok')['status'],'FIXTURE_PASS')
    def test_restricted_tool(self): self.assertFalse(self.run_fixture('unsafe')['checks']['restricted_tools_absent'])
    def test_wrong_version(self): self.assertFalse(self.run_fixture('wrong_version')['checks']['version_match'])
    def test_tool_error(self): self.assertEqual(self.run_fixture('tool_error')['status'],'FAIL')
    def test_snapshot_failure(self): self.assertEqual(self.run_fixture('snapshot_error')['status'],'FAIL')
    def test_inventory(self): self.assertEqual(self.run_fixture('ok').get('tool_names'),['list_pages','take_snapshot'])
    def test_page_id(self): self.assertTrue(self.run_fixture('page_id').get('checks',{}).get('take_snapshot',False))
    def test_nonblank_rejected(self): self.assertEqual(self.run_fixture('nonblank')['status'],'FAIL')
    def test_diagnostics(self):
        r=self.run_fixture('diagnostics')
        self.assertEqual(r.get('executed_tools'),['list_pages','take_snapshot','list_console_messages','list_network_requests'])
        self.assertIn('navigate_page',r.get('denied_tools',[]))
        self.assertEqual(r['status'],'FIXTURE_PASS')
    def test_diagnostics_error(self):
        self.assertEqual(self.run_fixture('diagnostics_error')['status'],'FAIL')
    def test_exited_server(self): self.assertEqual(probe([sys.executable,'-c','pass'],timeout=15,fixture=True)['status'],'FAIL')
if __name__=='__main__': unittest.main()
