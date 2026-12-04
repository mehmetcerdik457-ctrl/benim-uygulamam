import {open} from 'node:fs/promises';
import {constants} from 'node:fs';
import {
  embeddingOptionsFromEnvironment, makeEmbeddingBundle, openLocalEmbedding,
  validateDocumentIds, validateEmbeddingTexts
} from './embedding.mjs';

const inputPath = process.argv[2];
if (!inputPath || process.argv.length !== 3) throw new Error('Usage: node embedding-bundle.mjs input.json');
const maxInputBytes = 160 * 1024;
const inputFile = await open(inputPath, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
let input;
try {
  const file = await inputFile.stat();
  if (!file.isFile() || file.size < 1 || file.size > maxInputBytes) {
    throw new Error('Expected a nonempty regular input file up to 160 KiB');
  }
  const bytes = Buffer.alloc(maxInputBytes + 1);
  let length = 0;
  while (length < bytes.length) {
    const {bytesRead} = await inputFile.read(bytes, length, bytes.length - length, length);
    if (bytesRead === 0) break;
    length += bytesRead;
  }
  if (length > maxInputBytes) throw new Error('Embedding input exceeded 160 KiB');
  input = JSON.parse(new TextDecoder('utf-8', {fatal: true}).decode(bytes.subarray(0, length)));
} finally { await inputFile.close(); }

validateDocumentIds(Array.isArray(input?.documents) ? input.documents.map(document => document?.id) : null);
const docTexts = input.documents.map(document => document.text);
const queryTexts = [input.query?.text];
validateEmbeddingTexts(docTexts);
validateEmbeddingTexts(queryTexts);
const evaluator = await openLocalEmbedding(embeddingOptionsFromEnvironment());
try {
  const docVectors = await evaluator.embed(docTexts);
  const [queryVector] = await evaluator.embed(queryTexts);
  const documents = input.documents.map(({id}, index) => ({id, vector: docVectors[index]}));
  console.log(JSON.stringify(makeEmbeddingBundle(documents, queryVector)));
} finally { await evaluator.dispose(); }
