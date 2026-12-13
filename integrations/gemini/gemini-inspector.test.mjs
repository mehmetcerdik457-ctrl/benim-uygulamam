import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
const script=fileURLToPath(new URL('gemini-inspector.mjs',import.meta.url));
function run(args=[],env={}){
 const p=spawnSync(process.execPath,[script,...args],{encoding:'utf8',timeout:10000,env:{...env}});
 assert.equal(p.signal,null);assert.equal(p.stderr,'');
 return {code:p.status,receipt:JSON.parse(p.stdout)};
}
test('default mode reports missing credential without network',()=>{const x=run();assert.equal(x.code,0);assert.equal(x.receipt.status,'PREFLIGHT');assert.equal(x.receipt.keyConfigured,false);assert.equal(x.receipt.providerVerified,false);});
test('live mode requires explicit opt-in',()=>{const x=run(['--live'],{GEMINI_API_KEY:'fixture-secret',OMEGA_GEMINI_MODEL:'gemini-test'});assert.equal(x.code,2);assert.equal(x.receipt.status,'LIVE_NOT_AUTHORIZED');assert.ok(!JSON.stringify(x).includes('fixture-secret'));});
test('authorized live mode requires credential',()=>{const x=run(['--live'],{OMEGA_GEMINI_ALLOW_LIVE:'1',OMEGA_GEMINI_MODEL:'gemini-test'});assert.equal(x.code,2);assert.equal(x.receipt.status,'NOT_CONFIGURED');});
test('model check rejects unconfigured model',()=>{const x=run(['--model-check'],{GEMINI_API_KEY:'fixture-secret'});assert.equal(x.code,2);assert.equal(x.receipt.status,'NOT_CONFIGURED');});
test('local check executes authenticated MCP health',()=>{const x=run(['--local']);assert.equal(x.code,0);assert.equal(x.receipt.status,'LOCAL_PASS');assert.equal(x.receipt.providerVerified,false);assert.equal(x.receipt.deviceVerified,false);});
test('unknown argument rejected',()=>{const x=run(['--unknown']);assert.equal(x.code,2);assert.equal(x.receipt.status,'INVALID_MODE');});
