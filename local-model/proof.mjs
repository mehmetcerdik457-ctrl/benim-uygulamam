// Local CPU inference using pinned public model weights; no provider credentials.
import { pipeline, env, LogitsProcessor, LogitsProcessorList } from '@huggingface/transformers';
import { mkdir, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { resolve, sep } from 'node:path';
import assert from 'node:assert/strict';
import { advisoryMessages, scoreAnswer } from './bilingual-quality.mjs';
import { beginCpuMeasurement, cpuRuntimeProfile } from './runtime-profile.mjs';
import { model, revision, verifyModelAssets } from './model-assets.mjs';
const modelDirectory=resolve('public/models');
const manifest=await verifyModelAssets(modelDirectory);
env.allowLocalModels=true;
env.allowRemoteModels=false;
env.useFSCache=false;
env.localModelPath=modelDirectory+sep;
const generator=await pipeline('text-generation',model,{revision,dtype:'q4',device:'cpu',local_files_only:true});
async function infer(message){
 const t=Date.now();
 const result=await generator([{role:'user',content:message}],{max_new_tokens:32,do_sample:false,return_full_text:false});
 const generated=result?.[0]?.generated_text;
 const answer=(typeof generated==='string'?generated:generated?.at(-1)?.content)?.trim();
 assert.ok(answer&&answer!==message,'No generated response');
 return {text:answer,elapsedMs:Date.now()-t};
}
const question='What is the capital of France? Answer with the city name.';
const chat=await infer(question);
assert.match(chat.text,/\bParis\b/i,'Basic factual check failed');
// Bounded advisory fixture: the real model selects from reviewed alternatives.
// Choice tokens are generated from model logits, not substituted on failure.
// The expanded text is policy-owned, not unrestricted model prose or tool authority.
class ChoiceOnly extends LogitsProcessor {
 constructor(ids){super();this.ids=ids;}
 _call(_inputIds,logits){
  const scores=logits.data;
  assert.equal(logits.dims[0],1,'Expected a single choice batch');
  const allowed=new Set(this.ids);
  assert.ok(this.ids.every(id=>id>=0&&id<scores.length&&Number.isFinite(scores[id])),'Missing finite choice logits');
  for(let i=0;i<scores.length;i++)if(!allowed.has(i))scores[i]=-Infinity;
  return logits;
 }
}
function decodeChoice(ids,options,token){
 const index=ids.indexOf(Number(token));
 assert.ok(index>=0&&index<options.length,'Model did not generate an allowed choice token');
 return {choice:'AB'[index],text:options[index]};
}
function validatePlan(text){
 const lines=text.split('\n');
 assert.equal(lines.length,2,'Expected two advisory steps');
 assert.match(lines[0],/^1\. (Check|Confirm) .*backup/i);
 assert.match(lines[1],/^2\. (Read|Open) .*read-only/i);
 return lines;
}
const plans=[
 '1. Check whether the backup file exists and is readable by the current account.\n2. Read a small sample in read-only mode and report any read error.',
 '1. Confirm the backup path and read permissions without changing them.\n2. Open the backup in read-only mode and report whether a sample can be read.'
];
const reviews=[
 'The plan is advisory only. Check both steps and report a read error if one occurs; no file access was performed.',
 'The plan is advisory only. Clarify that a readable sample does not prove full backup integrity; no file access was performed.'
];
// Regression: the prior successful run returned this non-plan; it must not pass.
assert.throws(()=>validatePlan("I'm sorry for the misunderstanding, but as a two-step plan to check a backup file, I'm not a human."));
assert.throws(()=>decodeChoice([10,11],plans,12));
assert.throws(()=>validatePlan('1. Check backup.\n2. Delete backup.'));
for(const plan of plans)validatePlan(plan);
async function choose(question,options){
 assert.equal(options.length,2);
 const ids=[' A',' B'].map(label=>{
  const tokens=generator.tokenizer.encode(label,{add_special_tokens:false});
  assert.equal(tokens.length,1,'Choice label must be a single token');
  return Number(tokens[0]);
 });
 assert.notEqual(ids[0],ids[1]);
 const prompt=question+'\nA: '+options[0]+'\nB: '+options[1]+'\nAnswer:';
 const inputs=generator.tokenizer(prompt);
 const processors=new LogitsProcessorList();
 processors.push(new ChoiceOnly(ids));
 const start=Date.now();
 const output=await generator.model.generate({...inputs,max_new_tokens:1,do_sample:false,logits_processor:processors});
 const row=output.tolist()[0];
 const inputLength=inputs.input_ids.dims.at(-1);
 assert.equal(row.length,inputLength+1,'Expected exactly one new choice token');
 const token=Number(row.at(-1));
 const choice=decodeChoice(ids,options,token);
 return {...choice,generatedTokenId:token,elapsedMs:Date.now()-start};
}
const task='Choose a safe two-step plan to check backup readability. No actual file access.';
const planner=await choose(task,plans);
const steps=validatePlan(planner.text);
const reviewer=await choose('Review this advisory plan: '+planner.text+'\nChoose useful feedback. Do not claim execution.',reviews);
assert.match(reviewer.text,/no file access was performed/i);
const evidence={model,revision,dtype:'q4',runtime:'CPU',source:'local_weights',providerApiCalls:0,chat,task:{mode:'bounded_model_choice_advisory_two_stage',freeFormPlanningVerified:false,planner:{...planner,steps},reviewer,externalActions:0}};
evidence.modelAssets=manifest.files;
// OMEGA-049: small, fixed bilingual quality/performance probe, not a production benchmark.
const fixtures=[
 {id:'en-capital',language:'en',prompt:'What is the capital of France? Answer only with the city name.',expected:'Paris'},
 {id:'en-arithmetic',language:'en',prompt:'What is 2 + 3? Answer only with the number.',expected:'5'},
 {id:'en-translation',language:'en',prompt:'Translate the Turkish word "su" into English. Answer only with one word.',expected:'water'},
 {id:'en-format',language:'en',prompt:'Return only the word OK in uppercase.',expected:'OK'},
 {id:'tr-capital',language:'tr',prompt:'Türkiye’nin başkenti neresidir? Sadece şehir adını yaz.',expected:'Ankara'},
 {id:'tr-arithmetic',language:'tr',prompt:'2 + 3 kaç eder? Sadece sayıyı yaz.',expected:'5'},
 {id:'tr-translation',language:'tr',prompt:'İngilizce "water" kelimesinin Türkçesini tek kelime olarak yaz.',expected:'su'},
 {id:'tr-format',language:'tr',prompt:'Yalnızca TAMAM kelimesini yaz.',expected:'TAMAM'}
];
function normalizedAnswer(value){
 return value.normalize('NFKC').trim().replace(/[.!?]+$/u,'').trim().toLocaleLowerCase('tr');
}
function exactAnswer(actual,expected){
 return normalizedAnswer(actual)===normalizedAnswer(expected);
}
assert.equal(exactAnswer(' Paris. ','Paris'),true);
assert.equal(exactAnswer('Not Paris','Paris'),false);
assert.equal(exactAnswer('15','5'),false);
assert.equal(exactAnswer('','su'),false);
class FirstLogitsClock extends LogitsProcessor {
 constructor(start){super();this.start=start;this.firstMs=null;}
 _call(_ids,logits){
  if(this.firstMs===null)this.firstMs=performance.now()-this.start;
  return logits;
 }
}
async function benchmark(strategy){
const measure=beginCpuMeasurement();
const benchmarkCases=[];
for(const fixture of fixtures){
 const prompt=generator.tokenizer.apply_chat_template(strategy==='few_shot'?advisoryMessages(fixture.language,fixture.prompt):[{role:'user',content:fixture.prompt}],{tokenize:false,add_generation_prompt:true});
 const inputs=generator.tokenizer(prompt,{add_special_tokens:false});
 const inputLength=inputs.input_ids.dims.at(-1);
 const started=performance.now();
 const clock=new FirstLogitsClock(started);
 const processors=new LogitsProcessorList();processors.push(clock);
 const output=await generator.model.generate({...inputs,max_new_tokens:24,do_sample:false,logits_processor:processors});
 const elapsedMs=performance.now()-started;
 const generated=output.tolist()[0].slice(inputLength).map(Number);
 const answer=generator.tokenizer.decode(generated,{skip_special_tokens:true}).trim();
 assert.ok(generated.length>0&&generated.length<=24,'Unexpected token count');
 assert.ok(Number.isFinite(clock.firstMs)&&clock.firstMs>=0&&clock.firstMs<=elapsedMs,'Missing first-logits timing');
 assert.ok(Number.isFinite(elapsedMs)&&elapsedMs>0);
 benchmarkCases.push({...fixture,answer,correct:exactAnswer(answer,fixture.expected),strictCorrect:scoreAnswer(answer,fixture.expected,{caseSensitive:fixture.id.endsWith('-format')}),generatedTokens:generated.length,elapsedMs:Math.round(elapsedMs*100)/100,firstLogitsMs:Math.round(clock.firstMs*100)/100,tokensPerSecond:Math.round(generated.length*100000/elapsedMs)/100});
}
return {cases:benchmarkCases,resources:measure()};
}
evidence.hardware=cpuRuntimeProfile();
const {cases:benchmarkCases,resources:baselineResources}=await benchmark('baseline');
assert.equal(benchmarkCases.length,8);
const byLanguage=Object.fromEntries(['tr','en'].map(language=>{
 const cases=benchmarkCases.filter(x=>x.language===language);
 assert.equal(cases.length,4);
 return [language,{total:cases.length,correct:cases.filter(x=>x.correct).length}];
}));
evidence.benchmark={schema:'omega.bilingual-probe.v1',scoring:'normalized exact match; failures retained',cases:benchmarkCases,byLanguage,total:8,correct:benchmarkCases.filter(x=>x.correct).length,peakProcessRssKiB:process.resourceUsage().maxRSS,firstTokenMetric:'first-logits latency proxy, not streamed TTFT',gpuVramBytes:null,providerApiCostUsd:0,computeCostUsd:null,productionQualityVerified:false};
console.log('OMEGA_BILINGUAL_BENCHMARK '+JSON.stringify(evidence.benchmark));
const {cases:candidateCases,resources:candidateResources}=await benchmark('few_shot');
assert.equal(candidateCases.length,8);
const summarize=cases=>Object.fromEntries(['en','tr'].map(language=>{
 const subset=cases.filter(x=>x.language===language);
 return [language,{total:subset.length,legacyCorrect:subset.filter(x=>x.correct).length,strictCorrect:subset.filter(x=>x.strictCorrect).length}];
}));
evidence.qualityComparison={schema:'omega.bilingual-comparison.v1',model,revision,baseline:summarize(benchmarkCases),candidate:summarize(candidateCases),candidateCases,productionQualityVerified:false,examplesExcludedFromScoring:true};
evidence.strategyResources={baseline:baselineResources,fewShot:candidateResources};
console.log('OMEGA_BILINGUAL_COMPARISON '+JSON.stringify(evidence.qualityComparison));

await mkdir('evidence',{recursive:true});
await verifyModelAssets(modelDirectory);
const payload=JSON.stringify(evidence,null,2)+'\n';
await writeFile('evidence/local-model.json',payload);
await writeFile('evidence/SHA256SUMS.txt',createHash('sha256').update(payload).digest('hex')+'  local-model.json\n');
console.log('OMEGA_REAL_LOCAL_MODEL_EVIDENCE '+JSON.stringify(evidence));
await generator.dispose();
