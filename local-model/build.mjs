import { mkdir, copyFile, readdir } from 'node:fs/promises';
import { join } from 'node:path';
import { build as bundle } from 'esbuild';
import { prepareModelAssets } from './model-assets.mjs';

await prepareModelAssets('public/models', { allowDownload: process.env.OMEGA_SMOLLM_DOWNLOAD === '1' });
await mkdir('public/runtime', { recursive: true });
const source = 'node_modules/@huggingface/transformers/dist';
const files = await readdir(source);
if (!files.includes('transformers.web.min.js') || !files.some(name => name.endsWith('.wasm'))) {
  throw Error('Pinned runtime assets missing');
}
for (const name of files.filter(name => /\.(?:js|mjs|wasm)$/.test(name))) {
  await copyFile(join(source, name), join('public/runtime', name));
}
// Resolve browser bare package imports at build time and reject remaining imports.
const result = await bundle({
  entryPoints: [join(source, 'transformers.web.min.js')],
  outfile: 'public/runtime/transformers.web.min.js',
  bundle: true, platform: 'browser', format: 'esm', target: 'es2022', minify: true,
  metafile: true, logLevel: 'warning',
});
for (const output of Object.values(result.metafile.outputs)) {
  for (const item of output.imports || []) {
    if (item.external && !/^\.{1,2}\//.test(item.path)) {
      throw Error('Unbundled browser module: ' + item.path);
    }
  }
}
for (const name of ['local-model.html', 'local-worker.mjs', 'local-ui.mjs']) {
  await copyFile(name, join('public', name));
}
console.log('OMEGA_BROWSER_BUNDLE_OK');
