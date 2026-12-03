// Local CPU inference using pinned public model weights; no provider credentials.
import { pipeline, env } from '@huggingface/transformers';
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
const task='Make a two-step plan to check that a backup file is readable. No file access.';
const planner=await infer(task);
const reviewer=await infer('Review this proposed plan for clarity. Do not claim execution. Plan: '+planner.text.slice(0,500));
const evidence={model,revision,dtype:'q4',runtime:'CPU',source:'local_weights',providerApiCalls:0,chat,task:{mode:'advisory_two_stage',planner,reviewer,externalActions:0}};
await mkdir('evidence',{recursive:true});
const payload=JSON.stringify(evidence,null,2)+'\n';
await writeFile('evidence/local-model.json',payload);
await writeFile('evidence/SHA256SUMS.txt',createHash('sha256').update(payload).digest('hex')+'  local-model.json\n');
console.log('OMEGA_REAL_LOCAL_MODEL_EVIDENCE '+JSON.stringify(evidence));
await generator.dispose();
