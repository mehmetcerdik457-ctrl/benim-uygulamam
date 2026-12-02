import { mkdir,copyFile,readdir,readFile,rename,unlink } from 'node:fs/promises';import { join,dirname } from 'node:path';
import {build as bundle} from 'esbuild';
import {createHash} from 'node:crypto';import {createWriteStream} from 'node:fs';import {Readable,Transform} from 'node:stream';import {pipeline} from 'node:stream/promises';
await mkdir('public/runtime',{recursive:true});
const source='node_modules/@huggingface/transformers/dist';
const files=await readdir(source);
if(!files.includes('transformers.web.min.js')||!files.some(x=>x.endsWith('.wasm')))throw Error('Pinned runtime assets missing');
for(const x of files.filter(x=>/\.(?:js|mjs|wasm)$/.test(x)))await copyFile(join(source,x),join('public/runtime',x));
// Resolve browser bare package imports at build time; never load packages from a CDN.
const result=await bundle({entryPoints:[join(source,'transformers.web.min.js')],outfile:'public/runtime/transformers.web.min.js',bundle:true,platform:'browser',format:'esm',target:'es2022',minify:true,metafile:true,logLevel:'warning'});
for(const output of Object.values(result.metafile.outputs))for(const item of output.imports||[])if(item.external&&!/^\.{1,2}\//.test(item.path))throw Error('Unbundled browser module: '+item.path);
console.log('OMEGA_BROWSER_BUNDLE_OK');
for(const f of ['local-model.html','local-worker.mjs','local-ui.mjs'])await copyFile(f,join('public',f));

// Download only these immutable public model files at build time. No token is sent.
const model='onnx-community/SmolLM2-135M-Instruct-ONNX-MHA', revision='5b6682c7c9df18f004bfb7e635cba3f3d98537d8';
const items=['config.json','generation_config.json','tokenizer.json','tokenizer_config.json','special_tokens_map.json','merges.txt','vocab.json','onnx/model_q4.onnx'];
for(const name of items){
 const target=join('public/models',model,name);
 const limit=name.endsWith('.onnx')?200_000_000:5_000_000;
 await mkdir(dirname(target),{recursive:true});
 const response=await fetch('https://huggingface.co/'+model+'/resolve/'+revision+'/'+name,{signal:AbortSignal.timeout(120000),credentials:'omit'});
 if(!response.ok||!response.body)throw Error('Model asset unavailable: '+name+' HTTP '+response.status);
 const hash=createHash('sha256');let bytes=0;
 const meter=new Transform({transform(chunk,enc,cb){bytes+=chunk.length;if(bytes>limit)return cb(Error('Model asset size denied'));hash.update(chunk);cb(null,chunk)}});
 try{
  await pipeline(Readable.fromWeb(response.body),meter,createWriteStream(target+'.part'));
  const digest=hash.digest('hex');
  if(name.endsWith('.onnx')&&(bytes<100_000_000||digest!=='dc846d8aa41f67480f4b3f94b71ab78d5b229bb6da576d7d90b7510924eda615'))throw Error('Model weight SHA256 mismatch');
  await rename(target+'.part',target);
  console.log('MODEL_ASSET',name,bytes,digest);
 }catch(e){await unlink(target+'.part').catch(()=>{});throw e;}
}
