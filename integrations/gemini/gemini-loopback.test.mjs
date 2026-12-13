import {test} from 'node:test';
import assert from 'node:assert/strict';
import {randomBytes} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {runBridge} from './gemini-bridge.mjs';
import {createServer} from './readonly-http.mjs';

// Only the Google boundary is simulated. All MCP requests use a real local socket.
async function scenario(t,{task='omega_health',modelCall=task,args={},serverEnabled=true,badToken=false,bridgeEnabled=true}={}){
 const secret=randomBytes(32).toString('hex');
 const server=createServer({enabled:serverEnabled,token:secret});
 const requests=[];let hits=0;
 server.on('request',()=>{hits++;});
 await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});
 t.after(()=>new Promise(resolve=>{server.close(resolve);server.closeAllConnections();}));
 const port=server.address().port;
 const result=await runBridge({enabled:bridgeEnabled,apiKey:'fixture-only',model:'gemini-fixture',token:badToken?randomBytes(32).toString('hex'):secret,port,task,fetchImpl:async(url,options)=>{
  requests.push(url);
  if(url==='https://generativelanguage.googleapis.com/v1beta/interactions'){
   const body=JSON.parse(options.body);
   assert.equal(body.store,false);
   assert.equal(body.tools[0].name,task);
   assert.ok(!options.body.includes(secret));
   return new Response(JSON.stringify({steps:[{type:'function_call',name:modelCall,arguments:args}]}));
  }
  assert.equal(url,`http://127.0.0.1:${port}/mcp`);
  return fetch(url,options);
 }});
 return {result,requests,hits};
}
test('model fixture to real authenticated MCP health',async t=>{const x=await scenario(t);assert.equal(x.result.status,'OK');assert.equal(x.result.result.transport,'http-loopback');assert.equal(x.result.result.providerVerified,false);assert.equal(x.hits,1);assert.equal(x.requests.length,2);});
test('real MCP device unknown is preserved',async t=>{const x=await scenario(t,{task:'device_connection_count'});assert.equal(x.result.status,'OK');assert.equal(x.result.result.status,'UNKNOWN');assert.equal(x.result.result.count,null);assert.equal(x.hits,1);});
test('real MCP rejects mismatched bearer',async t=>{const x=await scenario(t,{badToken:true});assert.deepEqual(x.result,{status:'LOCAL_HTTP_ERROR',httpStatus:401});assert.equal(x.hits,1);});
test('real disabled MCP rejects valid bearer',async t=>{const x=await scenario(t,{serverEnabled:false});assert.deepEqual(x.result,{status:'LOCAL_HTTP_ERROR',httpStatus:503});assert.equal(x.hits,1);});
test('model cannot choose shell',async t=>{const x=await scenario(t,{modelCall:'run_shell'});assert.equal(x.result.status,'MODEL_CALL_DENIED');assert.equal(x.hits,0);assert.equal(x.requests.length,1);});
test('model cannot choose file path',async t=>{const x=await scenario(t,{args:{path:'/etc/passwd'}});assert.equal(x.result.status,'MODEL_CALL_DENIED');assert.equal(x.hits,0);});
test('disabled bridge never calls either endpoint',async t=>{const x=await scenario(t,{bridgeEnabled:false});assert.equal(x.result.status,'DISABLED');assert.equal(x.hits,0);assert.equal(x.requests.length,0);});
test('checked-in acceptance evidence must be observed exactly',async t=>{
 const source=new URL('../../evidence/omega-100-acceptance.json',import.meta.url);
 const before=readFileSync(source);
 const rows=JSON.parse(before.toString('utf8')).requirements;
 assert.equal(rows.length,100);
 const expected=Object.fromEntries([...new Set(rows.map(row=>row.status))].map(status=>[status,rows.filter(row=>row.status===status).length]));
 const x=await scenario(t,{task:'omega_acceptance_summary'});
 assert.equal(x.result.status,'OK');
 assert.deepEqual(x.result.result,{status:'OBSERVED',total:100,counts:expected});
 assert.deepEqual(readFileSync(source),before);
 assert.equal(x.hits,1);
 assert.equal(x.requests.length,2);
});
