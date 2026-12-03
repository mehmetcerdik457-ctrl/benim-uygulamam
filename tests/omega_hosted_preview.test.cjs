const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const {renderPreview}=require('../scripts/omega_hosted_preview.cjs');
test('protected hosted console contains no private status or direct backend path',()=>{
  const html=renderPreview(fs.readFileSync('web/omega-console.html','utf8'));
  assert.match(html,/OMEGA Kontrol Merkezi/);assert.match(html,/MoE residual toplamı/);
  assert.match(html,/fetch\('\/api\/health'/);assert.match(html,/fetch\('\/api\/owner-chat'/);
  assert.doesNotMatch(html,/__OMEGA_STATUS_JSON__|X-Omega-Owner-Proof|\/api\/v1\/owner\/chat|id="envelope"/);
  assert.match(html,/id="omega-data" type="application\/json">null/);
});
