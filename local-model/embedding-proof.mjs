import {createHash} from 'node:crypto';
import {mkdir, readFile, writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {embeddingLicense, embeddingModel} from './embedding-assets.mjs';
import {embeddingOptionsFromEnvironment, makeEmbeddingBundle, openLocalEmbedding} from './embedding.mjs';
import {beginCpuMeasurement, cpuRuntimeProfile} from './runtime-profile.mjs';

const fixtures = JSON.parse(await readFile(new URL('./embedding-fixtures.json', import.meta.url), 'utf8'));
const {documents, queries} = fixtures;
const hardware = cpuRuntimeProfile();
const measureLoad = beginCpuMeasurement();
const options = embeddingOptionsFromEnvironment();
const evaluator = await openLocalEmbedding(options);
const setup = measureLoad();
try {
  const measureDocuments = beginCpuMeasurement();
  const docVectors = await evaluator.embed(documents.map(doc => doc.text));
  const documentResources = measureDocuments();
  const measureQueries = beginCpuMeasurement();
  const queryVectors = [];
  const queryLatenciesMs = [];
  for (const {text} of queries) {
    const started = performance.now();
    const [vector] = await evaluator.embed([text]);
    queryVectors.push(vector);
    queryLatenciesMs.push(Math.round((performance.now() - started) * 100) / 100);
  }
  const queryResources = measureQueries();
  const vectorDocuments = documents.map(({id}, index) => ({id, vector: docVectors[index]}));

  const cases = queries.map(({id, language, expectedId}, index) => {
    const query = queryVectors[index];
    const ranked = vectorDocuments.map(doc => ({
      id: doc.id,
      score: doc.vector.reduce((sum, component, offset) => sum + component * query[offset], 0)
    })).sort((a, b) => b.score - a.score || a.id.localeCompare(b.id));
    return {id, language, expectedId, latencyMs: queryLatenciesMs[index], rank: ranked.findIndex(doc => doc.id === expectedId) + 1, ranked};
  });
  if (cases.some(testCase => testCase.rank === 0)) throw new Error('Fixture target is missing');
  const recallAt1 = cases.filter(testCase => testCase.rank === 1).length / cases.length;
  const recallAt3 = cases.filter(testCase => testCase.rank <= 3).length / cases.length;
  const mrr = cases.reduce((sum, testCase) => sum + 1 / testCase.rank, 0) / cases.length;
  const status = recallAt3 >= 0.8 ? 'PASS' : 'FAIL';
  const evidence = {
    schema: 'omega.embedding-evaluation.v1',
    status,
    model: embeddingModel,
    license: embeddingLicense,
    assets: evaluator.assets,
    assetAcquisition: options.assetDirectory ? 'verified-local-copy' : 'verified-public-download',
    hardware,
    setup,
    documentResources,
    queryResources,
    documentCount: documents.length,
    queryCount: queries.length,
    metrics: {recallAt1, recallAt3, meanReciprocalRank: mrr, minimumRecallAt3: 0.8},
    cases
  };

  const output = process.argv[2] ?? 'embedding-evidence';
  await mkdir(output, {recursive: true});
  const artifacts = {
    'evaluation.json': evidence,
    'sample-bundle.json': makeEmbeddingBundle(vectorDocuments, queryVectors[0])
  };
  const checksums = [];
  for (const [filename, data] of Object.entries(artifacts)) {
    const payload = JSON.stringify(data, null, 2) + '\n';
    await writeFile(join(output, filename), payload);
    checksums.push(`${createHash('sha256').update(payload).digest('hex')}  ${filename}`);
  }
  await writeFile(join(output, 'SHA256SUMS.txt'), checksums.join('\n') + '\n');
  console.log(JSON.stringify({status, model: embeddingModel.id, queryCount: queries.length, ...evidence.metrics}));
  if (status === 'FAIL') process.exitCode = 1;
} finally { await evaluator.dispose(); }
