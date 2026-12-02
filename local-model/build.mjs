import { mkdir,copyFile,readdir,readFile } from 'node:fs/promises';import { join } from 'node:path';
await mkdir('public/runtime',{recursive:true});
const source='node_modules/@huggingface/transformers/dist';
const files=await readdir(source);
if(!files.includes('transformers.web.min.js')||!files.some(x=>x.endsWith('.wasm')))throw Error('Pinned runtime assets missing');
for(const x of files.filter(x=>x==='transformers.web.min.js'||/^ort-.*\.(wasm|mjs)$/.test(x)))await copyFile(join(source,x),join('public/runtime',x));
for(const f of ['local-model.html','local-worker.mjs','local-ui.mjs'])await copyFile(f,join('public',f));
