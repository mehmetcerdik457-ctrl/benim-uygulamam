import { mkdir,copyFile,readdir,mkdtemp,rename,rm,writeFile } from 'node:fs/promises';import { join,dirname } from 'node:path';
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

// Hashes are from the successful pinned build in Actions run 46840204448.
const manifest = {
  model: 'onnx-community/SmolLM2-135M-Instruct-ONNX-MHA',
  revision: '5b6682c7c9df18f004bfb7e635cba3f3d98537d8',
  upstreamModel: 'https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct',
  upstreamLicense: 'Apache-2.0',
  upstreamLicenseSource: 'https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct#model-summary',
  evidence: 'https://github.com/mehmetcerdik457-ctrl/benim-uygulamam/actions/runs/46840204448',
  files: [
    {
      "path": "config.json",
      "size": 936,
      "sha256": "032600642205a8a9a5632f05bcc9460591852db72cdd484f5bd5d050aa687894"
    },
    {
      "path": "generation_config.json",
      "size": 132,
      "sha256": "3a6555a034b32bf2fc6d35cc16207dc95c8af520b2d45febe48a1ad6cb46ff63"
    },
    {
      "path": "tokenizer.json",
      "size": 2053526,
      "sha256": "139d2f4b4919b90953bdd3c0c40c94c9b23074799a766508dc3bf5eb8ab73351"
    },
    {
      "path": "tokenizer_config.json",
      "size": 3794,
      "sha256": "7b85619980209ca801effcd87e5df7084a21abc3d8b8d27003a6b4ffcce170ef"
    },
    {
      "path": "special_tokens_map.json",
      "size": 655,
      "sha256": "2b7379f3ae813529281a5c602bc5a11c1d4e0a99107aaa597fe936c1e813ca52"
    },
    {
      "path": "merges.txt",
      "size": 466391,
      "sha256": "0b54e8aa4e53d5383e2e4bc635a56b43f9647f7b13832d5d9ecd8f82dac4f510"
    },
    {
      "path": "vocab.json",
      "size": 800662,
      "sha256": "82b84012e3add4d01d12ba14442026e49b8cbbaead1f79ecf3d919784f82dc79"
    },
    {
      "path": "onnx/model_q4.onnx",
      "size": 182400492,
      "sha256": "dc846d8aa41f67480f4b3f94b71ab78d5b229bb6da576d7d90b7510924eda615"
    }
  ],
};
const pinnedSource = 'https://huggingface.co/' + manifest.model + '/resolve/' + manifest.revision + '/';
const output = join('public/models', manifest.model);
for (const {path: name, size, sha256} of manifest.files) {
  const target = join(output, name);
  await mkdir(dirname(target), {recursive: true});
  const response = await fetch(pinnedSource + name, {
    signal: AbortSignal.timeout(120_000),
    credentials: 'omit',
  });
  if (!response.ok || !response.body) throw Error('Model asset unavailable: ' + name + ' HTTP ' + response.status);
  const staging = await mkdtemp(join(dirname(target), '.omega-download-'));
  const temporary = join(staging, 'asset');
  try {
    const hash = createHash('sha256');
    let bytes = 0;
    const meter = new Transform({
      transform(chunk, enc, done) {
        bytes += chunk.length;
        if (bytes > size) return done(Error('Model asset exceeds pinned size: ' + name));
        hash.update(chunk);
        done(null, chunk);
      },
    });
    await pipeline(Readable.fromWeb(response.body), meter, createWriteStream(temporary));
    const digest = hash.digest('hex');
    if (bytes !== size) throw Error('Model asset size mismatch: ' + name);
    if (digest !== sha256) throw Error('Model asset SHA-256 mismatch: ' + name);
    await rename(temporary, target);
    console.log('MODEL_ASSET', name, bytes, digest);
  } finally {
    await rm(staging, {recursive: true, force: true});
  }
}
await writeFile(join(output, 'provenance.json'), JSON.stringify(manifest, null, 2) + '\n');
