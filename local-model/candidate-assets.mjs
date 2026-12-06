import {createHash} from 'node:crypto';
import {createReadStream,createWriteStream} from 'node:fs';
import {mkdir,mkdtemp,rename,rm,stat} from 'node:fs/promises';
import {join,dirname} from 'node:path';
import {Readable,Transform} from 'node:stream';
import {pipeline} from 'node:stream/promises';
export const model='onnx-community/Qwen2.5-0.5B-Instruct';
export const revision='516c8d04add8a80c5228f32102b57953b8d421a9';
export const dtype='q4';
// Published immutable Git blob IDs for metadata and LFS SHA-256 for weights.
export const assets=Object.freeze([
 ['config.json',678,'eea21cd6f7909a44509a193b7fcdac194766c904'],
 ['generation_config.json',242,'f602853d6100c43666f46c67b1c354fa15fe0b93'],
 ['tokenizer.json',7031673,'d24314ef7f0afd1b678c2e24c767e19f24f86b0e'],
 ['tokenizer_config.json',7306,'8adf747ccaf85ff9587338cee6ed6be027b98210'],
 ['special_tokens_map.json',613,'ac23c0aaa2434523c494330aeb79c58395378103'],
 ['added_tokens.json',605,'482ced4679301bf287ebb310bdd1790eb4514232'],
 ['merges.txt',1671853,'31349551d90c7606f325fe0f11bbb8bd5fa0d7c7'],
 ['vocab.json',2776833,'4783fe10ac3adce15ac8f358ef5462739852c569'],
 ['onnx/model_q4.onnx',786156820,'09235a3b1c135cd04ef570e5053b5c079e028078a2cc5f76ba6a251e91bf3296']
].map(Object.freeze));
export function integrityMeter(size,expected){
 if(!Number.isSafeInteger(size)||size<1||!/^([a-f0-9]{40}|[a-f0-9]{64})$/.test(expected))throw Error('Invalid asset pin');
 const sha256=createHash('sha256');
 const git=expected.length===40?createHash('sha1').update(`blob ${size}\0`):null;
 let bytes=0,finished=false;
 const stream=new Transform({transform(chunk,encoding,done){
  bytes+=chunk.length;
  if(bytes>size)return done(Error('Asset exceeds pinned size'));
  sha256.update(chunk);git?.update(chunk);done(null,chunk);
 }});
 return {stream,finish(){
  if(finished)throw Error('Already finalized');finished=true;
  if(bytes!==size)throw Error('Asset size mismatch');
  const digest=sha256.digest('hex');
  if((git?git.digest('hex'):digest)!==expected)throw Error('Asset digest mismatch');
  return {bytes,sha256:digest,pin:expected,pinType:git?'git-blob-sha1':'lfs-sha256'};
 }};
}
export async function stageVerifiedAsset(target,size,pin,openSource){
 await mkdir(dirname(target),{recursive:true});
 const staging=await mkdtemp(join(dirname(target),'.candidate-'));
 const temporary=join(staging,'asset');
 try{
  const meter=integrityMeter(size,pin);
  const source=await openSource();
  await pipeline(source,meter.stream,createWriteStream(temporary,{flags:'wx'}));
  const receipt=meter.finish();
  await rename(temporary,target);
  return receipt;
 }finally{await rm(staging,{recursive:true,force:true});}
}

async function openAsset(path,sourceDir){
 if(sourceDir){
  const source=join(sourceDir,path);
  if(!(await stat(source)).isFile())throw Error(`Asset is not a regular file: ${path}`);
  return createReadStream(source);
 }
 const response=await fetch(`https://huggingface.co/${model}/resolve/${revision}/${path}`,{credentials:'omit',signal:AbortSignal.timeout(240000)});
 if(!response.ok||!response.body)throw Error(`Asset HTTP ${response.status}: ${path}`);
 return Readable.fromWeb(response.body);
}

export async function prepareCandidateAssets(root,sourceDir){
 const targetRoot=join(root,model);
 const receipts=[];
 for(const [path,size,pin] of assets){
  const receipt=await stageVerifiedAsset(join(targetRoot,path),size,pin,()=>openAsset(path,sourceDir));
  receipts.push({path,...receipt});
 }
 return receipts;
}
