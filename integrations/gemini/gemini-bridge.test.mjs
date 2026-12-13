import {test} from 'node:test';
import assert from 'node:assert/strict';
import {runBridge} from './gemini-bridge.mjs';
const config={enabled:true,apiKey:'fixture-key',model:'gemini-test',token:'a'.repeat(64),port:8787,task:'omega_health'};
const answer={steps:[{type:'function_call',name:'omega_health',arguments:{},id:'call_1'}]};
function fixture(model=answer,status=200,local={jsonrpc:'2.0',id:1,result:{content:[{type:'text',text:'{"status":"OK"}'}]}}){const calls=[];return {calls,fetchImpl:async(url,options)=>{calls.push({url,options});return new Response(JSON.stringify(calls.length===1?model:local),{status:calls.length===1?status:200});}};}
const invoke=(f,overrides={})=>runBridge({...config,...overrides,fetchImpl:f.fetchImpl});
test('disabled denies all network',async()=>{const f=fixture();assert.equal((await invoke(f,{enabled:false})).status,'DISABLED');assert.equal(f.calls.length,0);});
test('missing key denies all network',async()=>{const f=fixture();assert.equal((await invoke(f,{apiKey:''})).status,'NOT_CONFIGURED');assert.equal(f.calls.length,0);});
test('unknown task denied',async()=>{const f=fixture();assert.equal((await invoke(f,{task:'run_shell'})).status,'INVALID_CONFIG');assert.equal(f.calls.length,0);});
test('invalid port denied',async()=>{const f=fixture();assert.equal((await invoke(f,{port:'8787/path'})).status,'INVALID_CONFIG');assert.equal(f.calls.length,0);});
test('valid call executes exactly one local tool, no upload',async()=>{const f=fixture();const r=await invoke(f);assert.equal(r.status,'OK');assert.equal(r.result.status,'OK');assert.equal(f.calls.length,2);assert.equal(f.calls[1].url,'http://127.0.0.1:8787/mcp');const body=JSON.parse(f.calls[0].options.body);assert.equal(body.store,false);assert.equal(body.tools.length,1);assert.equal(body.generation_config.max_output_tokens,512);assert.ok(!f.calls[0].options.body.includes(config.token));assert.ok(!f.calls[0].options.body.includes(config.apiKey));assert.equal(f.calls[0].options.redirect,'error');});
test('unapproved shell tool denied',async()=>{const f=fixture({steps:[{type:'function_call',name:'run_shell',arguments:{}}]});assert.equal((await invoke(f)).status,'MODEL_CALL_DENIED');assert.equal(f.calls.length,1);});
test('extra arguments denied',async()=>{const f=fixture({steps:[{type:'function_call',name:'omega_health',arguments:{path:'/etc/passwd'}}]});assert.equal((await invoke(f)).status,'MODEL_CALL_DENIED');assert.equal(f.calls.length,1);});
test('multiple model calls denied',async()=>{const f=fixture({steps:[...answer.steps,...answer.steps]});assert.equal((await invoke(f)).status,'MODEL_CALL_DENIED');assert.equal(f.calls.length,1);});
test('provider 403 mapped without response body',async()=>{const f=fixture({secret:'sensitive'},403);assert.deepEqual(await invoke(f),{status:'PROVIDER_HTTP_ERROR',httpStatus:403});});
test('provider 429 not retried',async()=>{const f=fixture({},429);assert.equal((await invoke(f)).httpStatus,429);assert.equal(f.calls.length,1);});
test('local RPC error fails closed',async()=>{const f=fixture(answer,200,{jsonrpc:'2.0',id:1,error:{code:-32602}});assert.equal((await invoke(f)).status,'LOCAL_RPC_ERROR');});
test('network failure redacted',async()=>{const r=await runBridge({...config,fetchImpl:async()=>{throw Error('fixture-key');}});assert.deepEqual(r,{status:'PROVIDER_NETWORK_ERROR'});});
