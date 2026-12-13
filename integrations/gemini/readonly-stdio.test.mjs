import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdtempSync,mkdirSync,copyFileSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
const call=(method,params={},id=1)=>({jsonrpc:'2.0',id,method,params});
function run(requests,enabled='1',evidence){
 const root=mkdtempSync(join(tmpdir(),'omega-mcp-'));const dir=join(root,'integrations','gemini');
 try{
  mkdirSync(dir,{recursive:true});
  for(const file of ['readonly-stdio.mjs','readonly-admission.mjs'])copyFileSync(new URL(file,import.meta.url),join(dir,file));
  if(evidence!==undefined){mkdirSync(join(root,'evidence'));writeFileSync(join(root,'evidence','omega-100-acceptance.json'),JSON.stringify(evidence));}
  const child=spawnSync(process.execPath,['readonly-stdio.mjs'],{cwd:dir,encoding:'utf8',input:requests.map(x=>JSON.stringify(x)).join('\n')+'\n',env:{...process.env,OMEGA_GEMINI_READONLY:enabled},timeout:5000});
  assert.equal(child.status,0,child.stderr);
  return child.stdout.trim().split('\n').filter(Boolean).map(JSON.parse);
 }finally{rmSync(root,{recursive:true,force:true});}
}
const init=call('initialize',{protocolVersion:'2025-11-25',capabilities:{},clientInfo:{name:'test',version:'1'}});
const ready={jsonrpc:'2.0',method:'notifications/initialized'};
const invoke=(name,args={})=>call('tools/call',{name,arguments:args},3);
function data(message){return JSON.parse(message.result.content[0].text);}
test('initialize returns negotiated legacy protocol',()=>assert.equal(run([init])[0].result.protocolVersion,'2025-11-25'));
test('disabled mode exposes no tools',()=>assert.deepEqual(run([init,ready,call('tools/list',{},2)],'0')[1].result.tools,[]));
test('enabled mode advertises only three read-only tools',()=>assert.deepEqual(run([init,ready,call('tools/list',{},2)])[1].result.tools.map(t=>t.name),['omega_health','omega_acceptance_summary','device_connection_count']));
test('local health returns actual scope',()=>assert.equal(data(run([init,ready,invoke('omega_health')])[1]).transport,'stdio'));
test('shell denied',()=>assert.ok(run([init,ready,invoke('run_shell',{cmd:'id'})])[1].error));
test('untrusted args denied',()=>assert.ok(run([init,ready,invoke('omega_health',{path:'/etc/passwd'})])[1].error));
test('disabled call denied',()=>assert.ok(run([init,ready,invoke('omega_health')],'0')[1].error));
test('call before handshake denied',()=>assert.ok(run([invoke('omega_health')])[0].error));
test('device count not fabricated',()=>assert.equal(data(run([init,ready,invoke('device_connection_count')])[1]).count,null));
test('missing acceptance evidence not fabricated',()=>assert.equal(data(run([init,ready,invoke('omega_acceptance_summary')])[1]).status,'UNKNOWN'));
const fixture={requirements:Array.from({length:100},(_,i)=>({id:'OMEGA-'+String(i+1).padStart(3,'0'),status:'BLOCKED'}))};
test('valid evidence counted without status promotion',()=>assert.deepEqual(data(run([init,ready,invoke('omega_acceptance_summary')],'1',fixture)[1]).counts,{BLOCKED:100}));
test('invalid evidence fails closed',()=>assert.equal(data(run([init,ready,invoke('omega_acceptance_summary')],'1',{requirements:[]})[1]).status,'UNKNOWN'));
