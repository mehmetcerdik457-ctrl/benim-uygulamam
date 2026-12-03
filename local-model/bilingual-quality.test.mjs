import assert from 'node:assert/strict';
import {test} from 'node:test';
import {advisoryMessages, scoreAnswer} from './bilingual-quality.mjs';
test('format instruction requires exact case',()=>{
 assert.equal(scoreAnswer('ok','OK',{caseSensitive:true}),false);
 assert.equal(scoreAnswer('TAMAM','TAMAM',{caseSensitive:true}),true);
 assert.equal(scoreAnswer('OK.','OK',{caseSensitive:true}),false);
});
test('natural answers retain prior normalization but reject extra or wrong content',()=>{
 assert.equal(scoreAnswer(' Paris. ','Paris'),true);
 assert.equal(scoreAnswer('Not Paris','Paris'),false);
 assert.equal(scoreAnswer('15','5'),false);
 assert.equal(scoreAnswer('İSTANBUL','İstanbul'),true);
});
test('candidate prompt uses language-specific examples and preserves held-out input',()=>{
 const question='Türkiye’nin başkenti neresidir? Sadece şehir adını yaz.';
 const messages=advisoryMessages('tr',question);
 assert.deepEqual(messages.at(-1),{role:'user',content:question});
 assert.equal(messages.filter(m=>m.role==='assistant').length,4);
 assert.ok(messages.slice(0,-1).every(m=>!m.content.includes('Ankara')&&!m.content.includes(question)));
 assert.notDeepEqual(advisoryMessages('en','Return only the word OK in uppercase.').slice(0,-1),messages.slice(0,-1));
 assert.throws(()=>advisoryMessages('xx','hello'),/language/);
 assert.throws(()=>advisoryMessages('tr',' '),/prompt/);
});
