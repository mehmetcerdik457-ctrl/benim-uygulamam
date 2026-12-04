import assert from 'node:assert/strict';
import { mkdir, mkdtemp, readFile, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { model, prepareModelAssets, verifyModelAssets } from './model-assets.mjs';

test('missing weights cannot trigger a network fetch without consent', async t => {
  const directory = await mkdtemp(join(tmpdir(), 'omega-missing-assets-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const fetchStub = t.mock.method(globalThis, 'fetch', async () => assert.fail('unexpected fetch'));
  await assert.rejects(prepareModelAssets(directory), /Set OMEGA_SMOLLM_DOWNLOAD=1/);
  await assert.rejects(verifyModelAssets(directory), /Missing or invalid pinned model asset/);
  assert.equal(fetchStub.mock.callCount(), 0);
});

test('tampered pinned bytes are preserved for diagnosis even with download consent', async t => {
  const directory = await mkdtemp(join(tmpdir(), 'omega-invalid-assets-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const modelDirectory = join(directory, model);
  await mkdir(modelDirectory, { recursive: true });
  const target = join(modelDirectory, 'config.json');
  const tampered = Buffer.alloc(936, 0x78);
  await writeFile(target, tampered);
  const fetchStub = t.mock.method(globalThis, 'fetch', async () => assert.fail('unexpected fetch'));
  await assert.rejects(prepareModelAssets(directory, { allowDownload: true }), /Invalid pinned model asset/);
  assert.deepEqual(await readFile(target), tampered);
  assert.equal(fetchStub.mock.callCount(), 0);
});

test('a symlink does not satisfy a pinned asset', async t => {
  const directory = await mkdtemp(join(tmpdir(), 'omega-linked-assets-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const modelDirectory = join(directory, model);
  await mkdir(modelDirectory, { recursive: true });
  await symlink(join(directory, 'missing'), join(modelDirectory, 'config.json'));
  const fetchStub = t.mock.method(globalThis, 'fetch', async () => assert.fail('unexpected fetch'));
  await assert.rejects(prepareModelAssets(directory, { allowDownload: true }), /Invalid pinned model asset/);
  assert.equal(fetchStub.mock.callCount(), 0);
});
