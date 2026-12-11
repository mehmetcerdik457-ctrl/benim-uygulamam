import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {createReadStream} from 'node:fs';
import {mkdir,mkdtemp,readFile,readdir,rm,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {Readable,Writable} from 'node:stream';
import {pipeline} from 'node:stream/promises';
import {integrityMeter,assets,model,prepareCandidateAssets,stageVerifiedAsset} from './candidate-assets.mjs';
const bytes=Buffer.from('synthetic asset');
const hash=createHash('sha256').update(bytes).digest('hex');
const git=createHash('sha1').update(`blob ${bytes.length}\0`).update(bytes).digest('hex');
async function feed(size,pin,input=bytes){
 const meter=integrityMeter(size,pin);
 await pipeline(Readable.from([input]),meter.stream,new Writable({write(_chunk,_encoding,done){done();}}));
 return meter.finish();
}
test('weight and metadata pins independently verify the same bytes',async()=>{
 assert.equal((await feed(bytes.length,hash)).sha256,hash);
 assert.equal((await feed(bytes.length,git)).sha256,hash);
});
test('tampered, truncated and oversized assets are denied',async()=>{
 await assert.rejects(feed(bytes.length,hash,Buffer.alloc(bytes.length)),/digest mismatch/);
 await assert.rejects(feed(bytes.length,git,bytes.subarray(1)),/size mismatch/);
 await assert.rejects(feed(bytes.length,hash,Buffer.concat([bytes,bytes])),/exceeds/);
});
test('candidate manifest contains one weight and immutable metadata pins',()=>{
 assert.equal(assets.filter(x=>x[0].endsWith('.onnx')).length,1);
 assert.equal(new Set(assets.map(x=>x[0])).size,assets.length);
 assert.ok(assets.every(([path,size,pin])=>!path.includes('..')&&size>0&&/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(pin)));
 assert.throws(()=>integrityMeter(0,hash),/Invalid/);
});

test('staging verifies a local copy and a later mismatch preserves it',async t=>{
 const root=await mkdtemp(join(tmpdir(),'omega-asset-test-'));
 t.after(()=>rm(root,{recursive:true,force:true}));
 const source=join(root,'source');
 const target=join(root,'verified');
 await writeFile(source,bytes);
 const receipt=await stageVerifiedAsset(target,bytes.length,hash,()=>createReadStream(source));
 assert.equal(receipt.sha256,hash);
 assert.deepEqual(await readFile(target),bytes);

 await writeFile(source,Buffer.alloc(bytes.length));
 await assert.rejects(stageVerifiedAsset(target,bytes.length,hash,()=>createReadStream(source)),/digest mismatch/);
 assert.deepEqual(await readFile(target),bytes);
 assert.deepEqual((await readdir(root)).sort(),['source','verified']);
});

test('missing or tampered pre-provisioned assets fail without network fallback',async t=>{
 const root=await mkdtemp(join(tmpdir(),'omega-asset-test-'));
 t.after(()=>rm(root,{recursive:true,force:true}));
 const source=join(root,'source');
 const target=join(root,'target');
 await mkdir(source);
 const fetch=t.mock.method(globalThis,'fetch',()=>{throw Error('Unexpected network request');});
 await assert.rejects(prepareCandidateAssets(target,source),{code:'ENOENT'});

 const [firstPath,firstSize]=assets[0];
 await writeFile(join(source,firstPath),Buffer.alloc(firstSize));
 await assert.rejects(prepareCandidateAssets(target,source),/digest mismatch/);
 assert.equal(fetch.mock.callCount(),0);
 assert.deepEqual(await readdir(join(target,model)),[]);
});
