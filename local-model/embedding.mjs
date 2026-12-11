import {pipeline} from '@huggingface/transformers';
import {mkdtemp, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {embeddingModel, embeddingModelFile, prepareEmbeddingAssets} from './embedding-assets.mjs';

export const maxTexts = 24;
const maxTextLength = 2048;
const idPattern = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;

export function validateEmbedding(vector) {
  if (!Array.isArray(vector) || vector.length !== embeddingModel.dimension) {
    throw new Error('Unexpected embedding dimension');
  }
  if ([...vector].some(value => typeof value !== 'number' || !Number.isFinite(value))) {
    throw new Error('Non-finite embedding component');
  }
  if (Math.abs(Math.hypot(...vector) - 1) > 0.001) throw new Error('Embedding must be L2 normalized');
  return vector;
}

export function validateDocumentIds(ids) {
  if (!Array.isArray(ids) || ids.length === 0 || ids.length > maxTexts) {
    throw new Error(`Expected 1 to ${maxTexts} document IDs`);
  }
  for (const id of ids) {
    if (typeof id !== 'string' || !idPattern.test(id)) throw new Error('Invalid document ID');
  }
  if (new Set(ids).size !== ids.length) throw new Error('Duplicate document ID');
}

export function validateEmbeddingTexts(texts) {
  if (!Array.isArray(texts) || texts.length === 0 || texts.length > maxTexts) {
    throw new Error(`Expected 1 to ${maxTexts} texts`);
  }
  for (const text of texts) {
    if (typeof text !== 'string' || !text.trim() || text.length > maxTextLength) {
      throw new Error(`Embedding text must have 1 to ${maxTextLength} characters`);
    }
  }
}

export async function openLocalEmbedding(options) {
  const root = await mkdtemp(join(tmpdir(), 'omega-embedding-'));
  try {
    const assets = await prepareEmbeddingAssets(root, options);
    const extractor = await pipeline('feature-extraction', root, {
      device: 'cpu',
      // Select the exact exported filename. The ONNX graph itself is INT8 quantized.
      dtype: 'fp32',
      model_file_name: embeddingModelFile,
      local_files_only: true
    });

    return {
      assets,
      async embed(texts) {
        validateEmbeddingTexts(texts);
        const tensor = await extractor(texts, {pooling: 'mean', normalize: true});
        const rows = tensor.tolist();
        if (rows.length !== texts.length) throw new Error('Unexpected embedding row count');
        return rows.map(validateEmbedding);
      },
      async dispose() {
        try { await extractor.dispose(); }
        finally { await rm(root, {recursive: true, force: true}); }
      }
    };
  } catch (error) {
    await rm(root, {recursive: true, force: true});
    throw error;
  }
}

export function makeEmbeddingBundle(documents, queryVector) {
  validateDocumentIds(Array.isArray(documents) ? documents.map(document => document?.id) : null);
  return {
    schema: 'omega.vector-bundle.v1',
    model: embeddingModel,
    documents: documents.map(({id, vector}) => ({id, vector: validateEmbedding(vector)})),
    query: {vector: validateEmbedding(queryVector)}
  };
}

export function embeddingOptionsFromEnvironment() {
  return {
    assetDirectory: process.env.OMEGA_EMBEDDING_ASSET_DIR,
    allowDownload: process.env.OMEGA_EMBEDDING_DOWNLOAD === '1'
  };
}
