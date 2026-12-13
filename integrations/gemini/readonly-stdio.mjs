import {createInterface} from 'node:readline';
import {readFileSync} from 'node:fs';
import {authorize} from './readonly-admission.mjs';
const enabled=process.env.OMEGA_GEMINI_READONLY==='1';
const protocol='2025-11-25';
const names=['omega_health','omega_acceptance_summary','device_connection_count'];
let initialized=false,ready=false;
const plain=x=>x!==null&&typeof x==='object'&&Object.getPrototypeOf(x)===Object.prototype;
const send=x=>process.stdout.write(JSON.stringify(x)+'\n');
function summary(){
 try{
  const rows=JSON.parse(readFileSync(new URL('../../evidence/omega-100-acceptance.json',import.meta.url),'utf8')).requirements;
  if(!Array.isArray(rows)||rows.length!==100||new Set(rows.map(r=>r.id)).size!==100||rows.some(r=>!/^OMEGA-\d{3}$/.test(r.id)||!['BLOCKED','PASS','FAIL','PARTIAL','UNKNOWN','ACCEPTED'].includes(r.status)))throw Error('invalid evidence');
  const counts={};for(const r of rows)counts[r.status]=(counts[r.status]??0)+1;
  return {status:'OBSERVED',total:rows.length,counts,source:'evidence/omega-100-acceptance.json'};
 }catch{return {status:'UNKNOWN',total:null,counts:null};}
}
function result(name){
 if(name==='omega_health')return {status:'OK',transport:'stdio',scope:'local_read_only',deviceVerified:false,providerVerified:false};
 if(name==='omega_acceptance_summary')return summary();
 return {status:'UNKNOWN',count:null,reason:'NO_AUTHENTICATED_DEVICE_SOURCE'};
}
for await(const line of createInterface({input:process.stdin,crlfDelay:Infinity})){
 let m;try{m=JSON.parse(line)}catch{send({jsonrpc:'2.0',id:null,error:{code:-32700,message:'Parse error'}});continue;}
 const valid=plain(m)&&m.jsonrpc==='2.0'&&typeof m.method==='string';
 const hasId=plain(m)&&Object.hasOwn(m,'id');
 const id=hasId&&(typeof m.id==='string'||Number.isSafeInteger(m.id))?m.id:null;
 const error=(code,message)=>send({jsonrpc:'2.0',id,error:{code,message}});
 const ok=result=>send({jsonrpc:'2.0',id,result});
 if(!valid||(hasId&&id===null)){error(-32600,'Invalid request');continue;}
 if(!hasId){if(initialized&&m.method==='notifications/initialized')ready=true;continue;}
 if(m.method==='initialize'&&!initialized){initialized=true;ok({protocolVersion:protocol,capabilities:{tools:{}},serverInfo:{name:'omega-gemini-readonly',version:'0.1.0'}});continue;}
 if(m.method==='ping'){ok({});continue;}
 if(!ready){error(-32000,'Initialize first');continue;}
 if(m.method==='tools/list'){ok({tools:enabled?names.map(name=>({name,description:'Read-only OMEGA observation: '+name,inputSchema:{type:'object',properties:{},additionalProperties:false},annotations:{readOnlyHint:true,destructiveHint:false,openWorldHint:false}})):[]});continue;}
 if(m.method==='tools/call'){
  if(!authorize(m.params,enabled).allowed){error(-32602,'Tool denied');continue;}
  ok({content:[{type:'text',text:JSON.stringify(result(m.params.name))}]});continue;
 }
 error(-32601,'Method not found');
}
