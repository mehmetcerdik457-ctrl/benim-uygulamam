// Explicit CI-only public model acquisition. No prompts or private data sent to a provider.
import {pipeline,env,LogitsProcessor,LogitsProcessorList} from '@huggingface/transformers';
import {mkdir,mkdtemp,rm,writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {model,revision,dtype,downloadCandidate} from './candidate-assets.mjs';
import {advisoryMessages,scoreAnswer} from './bilingual-quality.mjs';
if(process.env.OMEGA_CANDIDATE_DOWNLOAD!=='1')throw Error('Explicit candidate download consent required');
const root=await mkdtemp(join(tmpdir(),'omega-qwen-'));
let generator;
try{
 const assets=await downloadCandidate(root);
 env.allowLocalModels=true;env.allowRemoteModels=false;env.localModelPath=root+'/';env.useFSCache=false;
 generator=await pipeline('text-generation',model,{revision,dtype,device:'cpu'});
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
return benchmarkCases;
}

 const zeroShot=await benchmark('baseline'),fewShot=await benchmark('few_shot');
 const summarize=cases=>Object.fromEntries(['en','tr'].map(language=>{
  const subset=cases.filter(x=>x.language===language);assert.equal(subset.length,4);
  return [language,{total:4,legacyCorrect:subset.filter(x=>x.correct).length,strictCorrect:subset.filter(x=>x.strictCorrect).length}];
 }));
 const evidence={schema:'omega.candidate-model.v1',model,revision,dtype,upstream:'https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct',upstreamLicense:'Apache-2.0',runtime:'CPU',assets,zeroShot:summarize(zeroShot),fewShot:summarize(fewShot),zeroShotCases:zeroShot,fewShotCases:fewShot,peakProcessRssKiB:process.resourceUsage().maxRSS,firstTokenMetric:'first-logits latency proxy, not streamed TTFT',gpuVramBytes:null,providerApiCalls:0,productionQualityVerified:false};
 await mkdir('candidate-evidence',{recursive:true});
 const payload=JSON.stringify(evidence,null,2)+'\n';
 await writeFile('candidate-evidence/qwen.json',payload);
 await writeFile('candidate-evidence/SHA256SUMS.txt',createHash('sha256').update(payload).digest('hex')+'  qwen.json\n');
 console.log('OMEGA_QWEN_COMPARISON '+JSON.stringify({zeroShot:evidence.zeroShot,fewShot:evidence.fewShot}));
}finally{try{await generator?.dispose();}finally{await rm(root,{recursive:true,force:true});}}
