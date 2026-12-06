const assert = require('node:assert/strict');
const test = require('node:test');
const handler = require('../web-hosted/api/health.js');

const health = { status: 'PASS', scope: 'liveness-only' };
const unavailable = { status: 'UNAVAILABLE', scope: 'liveness-only' };

async function probe(method = 'GET') {
  const headers = {};
  const result = { headers };
  await handler({
    method, headers: { Authorization: 'synthetic', Cookie: 'synthetic' },
    query: { upstream: 'https://example.invalid' }, body: 'synthetic',
  }, {
    setHeader(name, value) { headers[name] = value; },
    status(code) { result.status = code; return this; },
    json(body) { result.body = body; return this; },
  });
  return result;
}

function upstream(body = health, status = 200, headers = {}) {
  return new Response(JSON.stringify(body), {
    status, headers: { 'Content-Type': 'application/json; charset=utf-8', ...headers },
  });
}

test('GET probes fixed upstream and relays only liveness', async (ctx) => {
  const fetch = ctx.mock.method(globalThis, 'fetch', async () =>
    upstream({ ...health, source_commit: 'a'.repeat(40), private: 'synthetic' }));
  const result = await probe();
  assert.deepEqual(result, {
    status: 200, body: { ...health, upstreamStatus: 200 },
    headers: { 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' },
  });
  assert.equal(fetch.mock.callCount(), 1);
  const [url, options] = fetch.mock.calls[0].arguments;
  assert.equal(url, 'https://omega-signed-backend.onrender.com/api/health');
  const { signal, ...request } = options;
  assert.ok(signal instanceof AbortSignal);
  assert.deepEqual(request, { method: 'GET', redirect: 'error', cache: 'no-store' });
});

test('other HTTP methods are denied before the upstream request', async (ctx) => {
  const fetch = ctx.mock.method(globalThis, 'fetch', async () => upstream());
  for (const method of ['HEAD', 'POST']) {
    const result = await probe(method);
    assert.equal(result.status, 405);
    assert.equal(result.headers.Allow, 'GET');
    assert.deepEqual(result.body, { error: 'METHOD_NOT_ALLOWED' });
  }
  assert.equal(fetch.mock.callCount(), 0);
});

for (const [name, response] of [
  ['redirect', () => upstream(health, 302)],
  ['non-200 success', () => upstream(health, 201)],
  ['different content type', () => upstream(health, 200, { 'Content-Type': 'application/json-other' })],
  ['oversized declared response', () => upstream(health, 200, { 'Content-Length': '4097' })],
  ['oversized streamed response', () => upstream({ ...health, padding: 'x'.repeat(4096) })],
  ['wrong health scope', () => upstream({ ...health, scope: 'owner-ready' })],
  ['invalid JSON', () => new Response('{', { headers: { 'Content-Type': 'application/json' } })],
  ['upstream timeout', () => { throw new Error('synthetic private timeout detail'); }],
]) {
  test(`health fails closed on ${name}`, async (ctx) => {
    ctx.mock.method(globalThis, 'fetch', async () => response());
    const result = await probe();
    assert.equal(result.status, 503);
    assert.deepEqual(result.body, unavailable);
  });
}
