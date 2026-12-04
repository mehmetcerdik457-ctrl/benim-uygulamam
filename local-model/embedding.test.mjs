import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {test} from 'node:test';
import {mkdtemp, rm, symlink, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {embeddingModel, prepareEmbeddingAssets} from './embedding-assets.mjs';
import {makeEmbeddingBundle, validateEmbedding, validateEmbeddingTexts} from './embedding.mjs';

const unit = Array.from({length: embeddingModel.dimension}, (_, index) => index === 0 ? 1 : 0);

test('vector bundles carry the explicit model revision, dimensions and opaque IDs', () => {
  const bundle = makeEmbeddingBundle([{id: 'fixture-tr-01', vector: unit}], unit);
  assert.equal(bundle.schema, 'omega.vector-bundle.v1');
  assert.deepEqual(bundle.model, embeddingModel);
  assert.deepEqual(bundle.documents, [{id: 'fixture-tr-01', vector: unit}]);
  assert.deepEqual(bundle.query, {vector: unit});
});

test('rejects duplicate IDs, references represented as paths and malformed vectors', () => {
  assert.throws(() => makeEmbeddingBundle([{id: 'a', vector: unit}, {id: 'a', vector: unit}], unit), /Duplicate/);
  assert.throws(() => makeEmbeddingBundle([{id: '../a', vector: unit}], unit), /Invalid document ID/);
  assert.throws(() => validateEmbedding([1]), /dimension/);
  assert.throws(() => validateEmbedding(unit.map(() => 0)), /normalized/);
  assert.throws(() => validateEmbedding(unit.map(() => NaN)), /Non-finite/);
  assert.throws(() => validateEmbedding(unit.map(String)), /Non-finite/);
  assert.throws(() => validateEmbedding(new Array(embeddingModel.dimension)), /Non-finite/);
});

test('bounds input before inference', () => {
  validateEmbeddingTexts(['kısa bir örnek', 'synthetic test']);
  assert.throws(() => validateEmbeddingTexts([]), /texts/);
  assert.throws(() => validateEmbeddingTexts([''.padEnd(2049, 'x')]), /characters/);
  assert.throws(() => validateEmbeddingTexts(['  ']), /characters/);
  assert.throws(() => validateEmbeddingTexts(Array(25).fill('x')), /texts/);
});

test('requires download consent and rejects corrupt local assets before network fallback', async t => {
  const root = await mkdtemp(join(tmpdir(), 'omega-embedding-test-'));
  t.after(() => rm(root, {recursive: true, force: true}));
  const fetch = t.mock.method(globalThis, 'fetch', () => { throw new Error('Unexpected network fetch'); });
  await assert.rejects(prepareEmbeddingAssets(join(root, 'staged')), /explicitly enable/);
  await writeFile(join(root, 'config.json'), Buffer.alloc(645));
  await assert.rejects(prepareEmbeddingAssets(join(root, 'staged'), {assetDirectory: root, allowDownload: true}), /digest mismatch/);
  assert.equal(fetch.mock.callCount(), 0);
});

test('bundle CLI rejects symlinks, oversized data and malformed UTF-8 before loading a model', async t => {
  const root = await mkdtemp(join(tmpdir(), 'omega-embedding-input-'));
  t.after(() => rm(root, {recursive: true, force: true}));
  const source = join(root, 'source.json');
  const linked = join(root, 'linked.json');
  const oversized = join(root, 'oversized.json');
  const malformed = join(root, 'malformed.json');
  await writeFile(source, '{}');
  await symlink(source, linked);
  await writeFile(oversized, Buffer.alloc(160 * 1024 + 1, 0x61));
  await writeFile(malformed, Buffer.from([0xff]));
  const cli = fileURLToPath(new URL('./embedding-bundle.mjs', import.meta.url));
  const cases = [[linked, /ELOOP/], [oversized, /160 KiB/], [malformed, /UTF-8/i]];
  for (const [path, error] of cases) {
    const result = spawnSync(process.execPath, [cli, path], {encoding: 'utf8', timeout: 8000});
    assert.equal(result.status, 1);
    assert.equal(result.stdout, '');
    assert.match(result.stderr, error);
  }
});
