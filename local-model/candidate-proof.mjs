// Score locally using verified pre-provisioned assets or an explicitly allowed public download.
import {pipeline,env,LogitsProcessor,LogitsProcessorList} from '@huggingface/transformers';
import {mkdir,mkdtemp,rm,writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {model,revision,dtype,prepareCandidateAssets} from './candidate-assets.mjs';
import {advisoryMessages,scoreAnswer} from './bilingual-quality.mjs';
import {beginCpuMeasurement,cpuRuntimeProfile} from './runtime-profile.mjs';
const sourceDir=process.env.OMEGA_CANDIDATE_ASSET_DIR;
if(!sourceDir&&process.env.OMEGA_CANDIDATE_DOWNLOAD!=='1'){
 throw Error('Set OMEGA_CANDIDATE_ASSET_DIR or explicitly consent with OMEGA_CANDIDATE_DOWNLOAD=1');
}
const root=await mkdtemp(join(tmpdir(),'omega-qwen-'));
let generator;
try{
 const assets=await prepareCandidateAssets(root,sourceDir);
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
// Frozen before the new run; neither these prompts nor their answers are used as few-shot examples.
const holdout=[
 {id:'hold-en-capital',language:'en',prompt:'What is the capital of Japan? Answer with the city only.',expected:'Tokyo'},
 {id:'hold-en-multiply',language:'en',prompt:'What is 3 multiplied by 7? Answer with just the number.',expected:'21'},
 {id:'hold-en-subtract',language:'en',prompt:'What is 19 minus 6? Answer with just the number.',expected:'13'},
 {id:'hold-en-translate-1',language:'en',prompt:'Translate the Turkish word "elma" into English. Return one word.',expected:'apple'},
 {id:'hold-en-translate-2',language:'en',prompt:'Translate the French word "chien" into English. Return one word.',expected:'dog'},
 {id:'hold-en-antonym',language:'en',prompt:'What is the opposite of hot? Return one word.',expected:'cold'},
 {id:'hold-en-color',language:'en',prompt:'What color is fresh grass? Return one word.',expected:'green'},
 {id:'hold-en-format',language:'en',prompt:'Return only READY in uppercase, without punctuation.',expected:'READY'},
 {id:'hold-tr-capital',language:'tr',prompt:'Japonya’nın başkenti neresidir? Sadece şehir adını yaz.',expected:'Tokyo'},
 {id:'hold-tr-multiply',language:'tr',prompt:'6 çarpı 7 kaç eder? Yalnızca sayıyı yaz.',expected:'42'},
 {id:'hold-tr-subtract',language:'tr',prompt:'29 eksi 12 kaç eder? Yalnızca sayıyı yaz.',expected:'17'},
 {id:'hold-tr-translate-1',language:'tr',prompt:'İngilizce "cat" kelimesini Türkçeye çevir. Tek kelime yaz.',expected:'kedi'},
 {id:'hold-tr-translate-2',language:'tr',prompt:'İngilizce "sun" kelimesini Türkçeye çevir. Tek kelime yaz.',expected:'güneş'},
 {id:'hold-tr-antonym',language:'tr',prompt:'Büyük kelimesinin zıt anlamlısı nedir? Tek kelime yaz.',expected:'küçük'},
 {id:'hold-tr-color',language:'tr',prompt:'Karın rengi nedir? Tek kelime yaz.',expected:'beyaz'},
 {id:'hold-tr-format',language:'tr',prompt:'Sadece HAZIR kelimesini büyük harflerle ve noktalamasız yaz.',expected:'HAZIR'}
];
assert.equal(new Set([...fixtures,...holdout].map(x=>x.id)).size,24);
assert.equal(new Set([...fixtures,...holdout].map(x=>x.prompt)).size,24);
for(const f of holdout){
 const examples=advisoryMessages(f.language,f.prompt).slice(0,-1);
 assert.ok(examples.every(m=>m.content!==f.prompt&&m.content!==f.expected),'Holdout overlaps examples');
}
const instruction={
 en:'Follow the user’s requested language and exact answer format. Give only the requested final answer, without explanation, labels, quotes or extra punctuation.',
 tr:'Kullanıcının istediği dile ve yanıt biçimine uy. Açıklama, etiket, tırnak veya fazladan noktalama ekleme; sadece istenen nihai yanıtı yaz.'
};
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
async function benchmark(strategy,cases=fixtures){
const measure=beginCpuMeasurement();
const benchmarkCases=[];
for(const fixture of cases){
 const messages=strategy==='baseline'?[{role:'user',content:fixture.prompt}]:advisoryMessages(fixture.language,fixture.prompt);
 if(strategy==='instructed_few_shot')messages.unshift({role:'system',content:instruction[fixture.language]});
 const prompt=generator.tokenizer.apply_chat_template(messages,{tokenize:false,add_generation_prompt:true});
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

 const hardware=cpuRuntimeProfile();
 const {cases:zeroShot,resources:zeroShotResources}=await benchmark('baseline');
 const {cases:fewShot,resources:fewShotResources}=await benchmark('few_shot');
 const {cases:holdoutFewShot,resources:holdoutFewShotResources}=await benchmark('few_shot',holdout);
 const {cases:holdoutInstructed,resources:holdoutInstructedResources}=await benchmark('instructed_few_shot',holdout);
 const summarize=cases=>Object.fromEntries(['en','tr'].map(language=>{
  const subset=cases.filter(x=>x.language===language);assert.ok(subset.length>0);
  return [language,{total:subset.length,legacyCorrect:subset.filter(x=>x.correct).length,strictCorrect:subset.filter(x=>x.strictCorrect).length}];
 }));
 const evidence={schema:'omega.candidate-model.v1',model,revision,dtype,upstream:'https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct',upstreamLicense:'Apache-2.0',runtime:'CPU',assets,zeroShot:summarize(zeroShot),fewShot:summarize(fewShot),zeroShotCases:zeroShot,fewShotCases:fewShot,holdoutFewShot:summarize(holdoutFewShot),holdoutInstructed:summarize(holdoutInstructed),holdoutFewShotCases:holdoutFewShot,holdoutInstructedCases:holdoutInstructed,holdoutNote:'16 new frozen bilingual prompts disjoint from examples and original eight; no production claim',peakProcessRssKiB:process.resourceUsage().maxRSS,firstTokenMetric:'first-logits latency proxy, not streamed TTFT',gpuVramBytes:null,providerApiCalls:0,productionQualityVerified:false};
 evidence.assetAcquisition=sourceDir?'verified-local-copy':'verified-public-download';
 evidence.hardware=hardware;
 evidence.strategyResources={zeroShot:zeroShotResources,fewShot:fewShotResources,holdoutFewShot:holdoutFewShotResources,holdoutInstructed:holdoutInstructedResources};
 await mkdir('candidate-evidence',{recursive:true});
 const payload=JSON.stringify(evidence,null,2)+'\n';
 await writeFile('candidate-evidence/qwen.json',payload);
 await writeFile('candidate-evidence/SHA256SUMS.txt',createHash('sha256').update(payload).digest('hex')+'  qwen.json\n');
 console.log('OMEGA_QWEN_COMPARISON '+JSON.stringify({zeroShot:evidence.zeroShot,fewShot:evidence.fewShot,holdoutFewShot:evidence.holdoutFewShot,holdoutInstructed:evidence.holdoutInstructed}));
}finally{try{await generator?.dispose();}finally{await rm(root,{recursive:true,force:true});}}
