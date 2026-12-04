import { createReadStream, constants } from 'node:fs';
import { mkdir, open, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { Readable, Writable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { integrityMeter, stageVerifiedAsset } from './candidate-assets.mjs';

// Pins come from the successful model build in Actions run 46840204448.
export const modelManifest = {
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

export const model = modelManifest.model;
export const revision = modelManifest.revision;

async function verifyModelAsset(target, size, sha256) {
  const file = await open(target, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const before = await file.stat({ bigint: true });
    if (!before.isFile() || before.size !== BigInt(size)) {
      throw Error('Model asset type or size mismatch');
    }
    const meter = integrityMeter(size, sha256);
    const sink = new Writable({ write(_chunk, _encoding, done) { done(); } });
    await pipeline(createReadStream(target, { fd: file.fd, autoClose: false }), meter.stream, sink);
    meter.finish();
    const after = await file.stat({ bigint: true });
    for (const field of ['dev', 'ino', 'size', 'mtimeNs', 'ctimeNs']) {
      if (before[field] !== after[field]) throw Error('Model asset changed during verification');
    }
  } finally {
    await file.close();
  }
}

export async function verifyModelAssets(modelsDirectory) {
  const output = join(modelsDirectory, model);
  for (const { path, size, sha256 } of modelManifest.files) {
    try {
      await verifyModelAsset(join(output, path), size, sha256);
    } catch {
      throw Error('Missing or invalid pinned model asset: ' + path);
    }
  }
  return modelManifest;
}

export async function prepareModelAssets(modelsDirectory, { allowDownload = false } = {}) {
  const output = join(modelsDirectory, model);
  const source = 'https://huggingface.co/' + model + '/resolve/' + revision + '/';
  for (const { path, size, sha256 } of modelManifest.files) {
    const target = join(output, path);
    try {
      await verifyModelAsset(target, size, sha256);
    } catch (error) {
      if (error?.code !== 'ENOENT') throw Error('Invalid pinned model asset: ' + path);
      if (allowDownload !== true) {
        throw Error('Missing pinned model asset. Set OMEGA_SMOLLM_DOWNLOAD=1 to download the pinned model.');
      }
      await stageVerifiedAsset(target, size, sha256, async () => {
        const response = await fetch(source + path, {
          credentials: 'omit', signal: AbortSignal.timeout(120_000),
        });
        if (!response.ok || !response.body) throw Error('Model asset unavailable: ' + path + ' HTTP ' + response.status);
        return Readable.fromWeb(response.body);
      });
    }
    console.log('MODEL_ASSET', path, size, sha256);
  }
  await mkdir(output, { recursive: true });
  await writeFile(join(output, 'provenance.json'), JSON.stringify(modelManifest, null, 2) + '\n');
}
