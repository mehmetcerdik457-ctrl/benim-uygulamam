import {createReadStream} from 'node:fs';
import {stat} from 'node:fs/promises';
import {join} from 'node:path';
import {Readable} from 'node:stream';
import {stageVerifiedAsset} from './candidate-assets.mjs';

export const embeddingModel = Object.freeze({
  id: 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',
  revision: 'e8f8c211226b894fcb81acc59f3b34ba3efd5f42',
  dimension: 384,
  normalization: 'l2'
});
export const embeddingLicense = 'Apache-2.0';
export const embeddingModelFile = 'model_qint8_avx512_vnni';
const assets = [
  ['config.json', 645, '6300193cb75e01cf80c96decef7187dfb33094d97cc1490b7ead6ff134476e4e'],
  ['tokenizer_config.json', 526, '5036ea374ffedd706e3bef33e2e0d6953cb868ef8a490e76e32ba0faa37a6b9b'],
  ['tokenizer.json', 9081518, '2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8'],
  [`onnx/${embeddingModelFile}.onnx`, 118412398, '783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672']
];

async function openAsset(file, assetDirectory) {
  if (assetDirectory) {
    const source = join(assetDirectory, file);
    if (!(await stat(source)).isFile()) throw new Error(`Expected a regular asset file: ${file}`);
    return createReadStream(source);
  }
  const url = `https://huggingface.co/${embeddingModel.id}/resolve/${embeddingModel.revision}/${file}`;
  const response = await fetch(url, {credentials: 'omit', signal: AbortSignal.timeout(240000)});
  if (!response.ok || !response.body) throw new Error(`Asset HTTP ${response.status}: ${file}`);
  return Readable.fromWeb(response.body);
}

export async function prepareEmbeddingAssets(root, {assetDirectory, allowDownload = false} = {}) {
  if (!assetDirectory && allowDownload !== true) {
    throw new Error('Set OMEGA_EMBEDDING_ASSET_DIR or explicitly enable OMEGA_EMBEDDING_DOWNLOAD=1');
  }

  const receipts = [];
  for (const [file, size, sha256] of assets) {
    const receipt = await stageVerifiedAsset(join(root, file), size, sha256,
      () => openAsset(file, assetDirectory));
    receipts.push({file, size: receipt.bytes, sha256: receipt.sha256});
  }
  return receipts;
}
