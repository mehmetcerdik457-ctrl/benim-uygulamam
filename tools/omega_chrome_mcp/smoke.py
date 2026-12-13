"""Read-only MCP smoke test. No personal browser, credentials, or URL navigation."""
import argparse, json, os, queue, re, subprocess, sys, threading, time
from pathlib import Path

VERSION = '1.16.0'
FLAGS = ['--headless=true', '--isolated=true', '--usageStatistics=false',
         '--performanceCrux=false', '--categoryInput=false',
         '--javascriptEvaluation=false', '--fileNavigations=false',
         '--experimentalDevtools=false']
REQUIRED = {'list_pages', 'take_snapshot'}
DIAGNOSTICS = ('list_console_messages', 'list_network_requests')
ALLOWED = REQUIRED | set(DIAGNOSTICS)
FORBIDDEN = {'evaluate_script', 'click', 'fill', 'upload_file', 'type_text'}

def probe(command, timeout=30, fixture=False):
    receipt = {'version_requested': VERSION, 'fixture': fixture, 'checks': {}, 'status': 'FAIL'}
    p = None
    reader_thread = None
    q = queue.Queue()
    try:
        # No credentials inherited from the calling shell.
        env = {k:v for k,v in os.environ.items() if k in {'PATH','HOME','USERPROFILE','SystemRoot','SYSTEMROOT','TEMP','TMP','TMPDIR','LANG','LOCALAPPDATA','APPDATA','DISPLAY','XDG_RUNTIME_DIR'}}
        env.update({'CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS':'1','npm_config_fetch_retries':'0','npm_config_fetch_timeout':'10000'})
        p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8', env=env)
        def reader():
            for line in p.stdout:
                q.put(line)
            q.put(None)
        reader_thread = threading.Thread(target=reader, daemon=True)
        reader_thread.start()
        def send(obj):
            p.stdin.write(json.dumps(obj)+'\n'); p.stdin.flush()
        def rpc(i, method, params):
            send({'jsonrpc':'2.0','id':i,'method':method,'params':params})
            deadline = time.monotonic()+timeout
            while True:
                remaining = deadline-time.monotonic()
                if remaining <= 0: raise TimeoutError(method)
                try: line = q.get(timeout=remaining)
                except queue.Empty: raise TimeoutError(method) from None
                if line is None: raise RuntimeError('MCP server exited during '+method)
                msg=json.loads(line)
                if msg.get('id') != i: continue
                if 'error' in msg: raise RuntimeError('JSON-RPC error in '+method)
                return msg['result']
        init=rpc(1,'initialize',{'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'omega-smoke','version':'1.0.0'}})
        receipt['server_info']=init.get('serverInfo',{})
        receipt['checks']['initialize']=bool(init.get('protocolVersion') == '2025-11-25' and 'tools' in init.get('capabilities',{}))
        receipt['checks']['version_match']=init.get('serverInfo',{}).get('version')==VERSION
        send({'jsonrpc':'2.0','method':'notifications/initialized'})
        names=set(); schemas={}; cursor=None; seen=set(); i=2
        while True:
            result=rpc(i,'tools/list',{'cursor':cursor} if cursor else {})
            for t in result['tools']:
                names.add(t['name']); schemas[t['name']]=t.get('inputSchema',{})
            cursor=result.get('nextCursor'); i+=1
            if not cursor: break
            if cursor in seen or i>20: raise RuntimeError('Invalid tool pagination')
            seen.add(cursor)
        receipt['tools_count']=len(names)
        receipt['tool_names']=sorted(names)
        receipt['allowed_tools']=sorted(names & ALLOWED)
        receipt['denied_tools']=sorted(names - ALLOWED)
        receipt['executed_tools']=[]
        receipt['checks']['required_tools']=(REQUIRED if fixture else ALLOWED)<=names
        def call_tool(request_id, name, page_id=None):
            if name not in ALLOWED or name not in names:
                raise PermissionError('Tool not allowed')
            required=set(schemas[name].get('required',[]))
            if name=='list_pages':
                if page_id is not None or required: raise PermissionError('Unexpected list_pages arguments')
                args={}
            else:
                if type(page_id) is not int or page_id<0 or required-{'pageId'}:
                    raise PermissionError('Invalid page scope or schema')
                args={'pageId':page_id} if 'pageId' in required else {}
            response=rpc(request_id,'tools/call',{'name':name,'arguments':args})
            if not response.get('isError',False) and response.get('content'):
                receipt['executed_tools'].append(name)
            return response
        receipt['checks']['restricted_tools_absent']=not bool(FORBIDDEN&names)
        receipt['unexpected_restricted_tools']=sorted(FORBIDDEN&names)
        if all(receipt['checks'].values()):
            result=call_tool(i,'list_pages')
            receipt['checks']['list_pages']=not result.get('isError',False) and bool(result.get('content'))
        else: receipt['checks']['list_pages']=False
        receipt['checks']['take_snapshot']=False
        if all(v for k,v in receipt['checks'].items() if k!='take_snapshot'):
            text='\n'.join(c.get('text','') for c in result['content'] if c.get('type')=='text')
            # Never inspect an existing nonblank page; the isolated runner must start on about:blank.
            page_ids=re.findall(r'^\s*(\d+):\s+about:blank(?:\s+\[selected\])?\s*$',text,re.M)
            page_rows=re.findall(r'^\s*\d+:\s+.+$',text,re.M)
            if len(page_ids)!=1 or len(page_rows)!=1:
                raise RuntimeError('Expected exactly one blank test page')
            page_id=int(page_ids[0])
            snapshot=call_tool(i+1,'take_snapshot',page_id)
            receipt['checks']['take_snapshot']=not snapshot.get('isError',False) and any(c.get('type')=='text' and bool(c.get('text','').strip()) for c in snapshot.get('content',[]))
            for j,name in enumerate(DIAGNOSTICS,i+2):
                if name not in names and fixture: continue
                receipt['checks'][name]=False
                if not all(v for k,v in receipt['checks'].items() if k!=name): break
                diagnostic=call_tool(j,name,page_id)
                receipt['checks'][name]=not diagnostic.get('isError',False) and any(c.get('type')=='text' and bool(c.get('text','').strip()) for c in diagnostic.get('content',[]))
        if all(receipt['checks'].values()): receipt['status']='FIXTURE_PASS' if fixture else 'PASS'
    except Exception as e:
        receipt['error']=f'{type(e).__name__}: {e}'
    finally:
        if p is not None:
            p.terminate()
            try: p.wait(timeout=3)
            except subprocess.TimeoutExpired: p.kill(); p.wait()
            if reader_thread is not None: reader_thread.join(timeout=2)
            p.stdin.close()
            p.stdout.close()
    return receipt

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true',help='Download pinned package via npm and run the official server')
    parser.add_argument('--output',default='receipt.json')
    args=parser.parse_args()
    if not args.live: parser.error('Use --live to explicitly allow npm package installation and execution.')
    if hasattr(os,'geteuid') and os.geteuid()==0: parser.error('Run as a regular user with Chrome sandbox enabled.')
    if not sys.platform.startswith(('linux','darwin')): parser.error('This runner supports Linux/macOS.')
    result=probe(['npx','--yes','chrome-devtools-mcp@'+VERSION,*FLAGS],timeout=45)
    Path(args.output).write_text(json.dumps(result,indent=2)+'\n'); print(json.dumps(result,indent=2)); return 0 if result['status']=='PASS' else 1
if __name__=='__main__': raise SystemExit(main())
