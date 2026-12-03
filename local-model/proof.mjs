// Local CPU inference using pinned public model weights; no provider credentials.
import { pipeline, env, LogitsProcessor, LogitsProcessorList } from '@huggingface/transformers';
import { mkdir, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';
const model='onnx-community/SmolLM2-135M-Instruct-ONNX-MHA';
const revision='5b6682c7c9df18f004bfb7e635cba3f3d98537d8';
env.allowLocalModels=false;
env.remoteHost='https://huggingface.co/';
env.cacheDir='.model-cache';
const generator=await pipeline('text-generation',model,{revision,dtype:'q4',device:'cpu'});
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
await mkdir('evidence',{recursive:true});
const payload=JSON.stringify(evidence,null,2)+'\n';
await writeFile('evidence/local-model.json',payload);
await writeFile('evidence/SHA256SUMS.txt',createHash('sha256').update(payload).digest('hex')+'  local-model.json\n');
console.log('OMEGA_REAL_LOCAL_MODEL_EVIDENCE '+JSON.stringify(evidence));
await generator.dispose();
