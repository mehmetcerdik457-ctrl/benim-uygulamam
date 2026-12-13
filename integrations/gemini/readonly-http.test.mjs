import {test,after} from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from './readonly-http.mjs';
import {randomBytes} from 'node:crypto';
const token=randomBytes(32).toString('hex');
const servers=[];
async function start(enabled=true,secret=token){const s=createServer({enabled,token:secret});servers.push(s);await new Promise(r=>s.listen(0,'127.0.0.1',r));return 'http://127.0.0.1:'+s.address().port;}
after(async()=>{await Promise.all(servers.map(s=>new Promise(r=>s.close(r))));});
const rpc=(method,params={})=>({jsonrpc:'2.0',id:1,method,params});
const tool=(name,args={})=>rpc('tools/call',{name,arguments:args});
async function post(url,body,headers={},auth=token){return fetch(url+'/mcp',{method:'POST',headers:{'Content-Type':'application/json',Accept:'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25',...(auth?{Authorization:'Bearer '+auth}:{}),...headers},body:JSON.stringify(body)});}
const data=async r=>JSON.parse((await r.json()).result.content[0].text);
test('missing token rejected',async()=>assert.equal((await post(await start(),rpc('tools/list'),{},'')).status,401));
test('wrong token rejected',async()=>assert.equal((await post(await start(),rpc('tools/list'),{},'wrong')).status,401));
test('disabled server rejects authenticated calls',async()=>assert.equal((await post(await start(false),rpc('tools/list'))).status,503));
test('weak configuration rejected',()=>assert.throws(()=>createServer({enabled:true,token:'weak'})));
test('foreign origin rejected',async()=>assert.equal((await post(await start(),rpc('tools/list'),{Origin:'https://example.com'})).status,403));
test('initialize and discover restricted tools',async()=>{const u=await start();const init=await post(u,rpc('initialize',{protocolVersion:'2025-11-25',capabilities:{},clientInfo:{name:'test',version:'1'}}));assert.equal((await init.json()).result.protocolVersion,'2025-11-25');assert.deepEqual((await (await post(u,rpc('tools/list'))).json()).result.tools.map(t=>t.name),['omega_health','omega_acceptance_summary','device_connection_count']);});
test('health is local only',async()=>assert.equal((await data(await post(await start(),tool('omega_health')))).transport,'http-loopback'));
test('shell denied',async()=>assert.ok((await (await post(await start(),tool('run_shell',{cmd:'id'}))).json()).error));
test('extra arguments denied',async()=>assert.ok((await (await post(await start(),tool('omega_health',{path:'/etc/passwd'}))).json()).error));
test('device state remains unknown',async()=>assert.equal((await data(await post(await start(),tool('device_connection_count')))).count,null));
test('oversized body denied',async()=>assert.equal((await post(await start(),rpc('ping',{x:'x'.repeat(20000)}))).status,413));
test('unsupported version denied',async()=>assert.equal((await post(await start(),rpc('tools/list'),{'MCP-Protocol-Version':'invalid'})).status,400));
test('GET stream not implemented',async()=>assert.equal((await fetch((await start())+'/mcp',{headers:{Authorization:'Bearer '+token}})).status,405));
test('other endpoint denied',async()=>assert.equal((await fetch((await start())+'/other')).status,404));
