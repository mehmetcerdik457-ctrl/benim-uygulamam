const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('web/omega-console.html','utf8');
function engine(){
  const match = html.match(/\/\* OMEGA_NUMERIC_BEGIN \*\/([\s\S]*?)\/\* OMEGA_NUMERIC_END \*\//);
  assert.ok(match, 'V7 numerical core must be present in the actual console');
  return vm.runInNewContext(match[1] + '\n;omegaNumeric');
}
test('eight archived tables, known classical sums and dynamic positions',()=>{
  const e=engine();
  const r=e.calculate('الله','kabir');
  assert.equal(r.total,66);
  assert.equal(e.calculate('محمد','kabir').total,92);
  assert.equal(e.calculate('اب','positions').total,3);
  assert.equal(Object.keys(e.tables).length,8);
  for(const t of Object.values(e.tables)) if(!t.dynamic) assert.equal(t.values.length,28);
});
test('all archived static values preserved for the entire alphabet',()=>{
  const e=engine(), text='ابجدهوزحطيكلمنسعفصقرشتثخذضظغ';
  for(const [k,t] of Object.entries(e.tables)){
    const r=e.calculate(text,k);
    assert.equal(r.total,t.dynamic?406:t.values.reduce((a,b)=>a+b,0));
  }
  assert.equal(e.calculate('اب','harfi').total,114);
  assert.equal(e.calculate('اب','basit').total,630);
});
test('embedding and MoE route weights obey source invariants',()=>{
  const e=engine(), a=e.calculate('محمد','kabir'), b=e.calculate('محمد','maratib');
  assert.ok(a.rmsError<1e-5);
  assert.ok(a.routeError<1e-12);
  assert.notEqual(a.embeddingSum,b.embeddingSum);
  for(const row of a.routes){
    assert.equal(row.groups.length,2);
    assert.equal(new Set(row.experts).size,4);
    assert.ok(row.experts.every(x=>row.groups.includes(Math.floor(x/4))));
    assert.ok(row.weights.every(x=>Number.isFinite(x)&&x>0));
  }
  assert.equal(JSON.stringify(a),JSON.stringify(e.calculate('محمد','kabir')));
});
test('input is bounded and unsupported characters fail closed',()=>{
  const e=engine();
  for(const s of ['', 'abc','اa','ا'.repeat(257)]) assert.throws(()=>e.calculate(s,'kabir'));
  assert.throws(()=>e.calculate('اب','unknown'));
  assert.equal(e.calculate('مُحَمَّد','kabir').total,92);
});
test('actual UI exposes table selection and numerical output',()=>{
  assert.match(html,/id="numeric-table"/);
  assert.match(html,/id="numeric-details"/);
  assert.match(html,/omegaNumeric\.calculate\(/);
});
test('V7 causal attention preserves norms, masks future tokens and normalizes rows',()=>{
  const e=engine();
  for(const text of ['ا','اب','محمد','ا'.repeat(256)]){
    const r=e.calculate(text,'kabir'),a=r.attention,n=r.length;
    assert.ok(a, 'attention metrics must exist');
    assert.ok(a.ropeNormError < 1e-9);
    assert.equal(a.futureMass,0);
    assert.ok(a.rowSumError < 1e-12);
    assert.equal(a.allowedCells,n*(n+1)/2);
    assert.equal(a.maskedCells,n*(n-1)/2);
    assert.equal(a.output.length,n);
    assert.ok(a.output.every(row=>row.length===4&&row.every(Number.isFinite)));
    assert.ok(Number.isFinite(a.outputSum));
  }
  const one=e.calculate('ا','kabir').attention.output[0];
  const two=e.calculate('اا','kabir').attention.output[0];
  assert.deepEqual(Array.from(one),Array.from(two));
});

test('V7 expert FFN and ascending Kabir decomposition preserve arithmetic contracts',()=>{
  const e=engine();
  for(const s of ['ا','اب','محمد','غ'.repeat(256)]){
    const a=e.calculate(s,'kabir');
    assert.equal(a.ffn.contributions,4*a.length);
    assert.equal(a.ffn.output.length,a.length);
    assert.ok(a.ffn.output.every(r=>r.length===8&&r.every(Number.isFinite)));
    assert.ok(Math.abs(a.ffn.routedSum+a.ffn.sharedSum-a.ffn.outputSum)<1e-8);
    assert.equal(e.calculate(a.kabirDecomposition,'kabir').total,a.total);
    assert.equal(a.attention.futureMass,0);
  }
  assert.equal(e.calculate('اب','kabir').kabirDecomposition,'ج');
  assert.equal(e.calculate('اب','saghir').kabirDecomposition,'ج');
});
