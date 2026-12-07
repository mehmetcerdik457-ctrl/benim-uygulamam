const test=require('node:test');const assert=require('node:assert/strict');
const handler=require('../web-hosted/api/owner-chat.js');
const envelope=()=>({body:'{ "provider":"openai", "message":"Merhaba", "allow_external":true, "attachments":[] }',headers:{'X-Omega-Owner-Id':'owner-test','X-Omega-Device-Id':'a'.repeat(64),'X-Omega-Timestamp':'1796191200','X-Omega-Nonce':'b'.repeat(32),'X-Omega-Owner-Proof':'synthetic','X-Omega-Device-Proof':'synthetic'}});
test('signed envelope preserves exact bytes and rejects extra headers and missing consent',()=>{
 const e=envelope();assert.equal(handler.parseEnvelope(e).body,e.body);
 assert.throws(()=>handler.parseEnvelope({...e,headers:{...e.headers,Authorization:'bad'}}));
 assert.throws(()=>handler.parseEnvelope({...e,body:e.body.replace('true','false')}));
 assert.throws(()=>handler.parseEnvelope({...e,body:e.body.replace('openai','research')}));
});
test('proxy denies cross-origin and unsigned requests before any network call',async()=>{
 for(const [headers,body,status] of [[{'content-type':'application/json',host:'example.test',origin:'https://other.test'},envelope(),403],[{'content-type':'application/json',host:'example.test',origin:'https://example.test'},{},400]]){
 let observed;const res={setHeader(){},status(n){observed=n;return this},json(v){return v}};
 await handler({method:'POST',headers,body},res);assert.equal(observed,status);
 }
});
