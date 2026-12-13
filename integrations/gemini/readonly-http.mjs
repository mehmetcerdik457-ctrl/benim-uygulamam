import {createServer as http} from 'node:http';
import {timingSafeEqual} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {authorize} from './readonly-admission.mjs';
const protocol='2025-11-25', maxBody=16384;
const names=['omega_health','omega_acceptance_summary','device_connection_count'];
const plain=x=>x!==null&&typeof x==='object'&&Object.getPrototypeOf(x)===Object.prototype;
function observe(name){
 if(name==='omega_health')return {status:'OK',transport:'http-loopback',scope:'read_only',providerVerified:false,deviceVerified:false};
 if(name==='device_connection_count')return {status:'UNKNOWN',count:null,reason:'NO_AUTHENTICATED_DEVICE_SOURCE'};
 try{
  const rows=JSON.parse(readFileSync(new URL('../../evidence/omega-100-acceptance.json',import.meta.url),'utf8')).requirements;
  const validIds=new Set(Array.from({length:100},(_,i)=>'OMEGA-'+String(i+1).padStart(3,'0')));
  if(!Array.isArray(rows)||rows.length!==100||rows.some(r=>!plain(r)||!validIds.delete(r.id)||!['BLOCKED','PASS','FAIL','PARTIAL','UNKNOWN','ACCEPTED'].includes(r.status)))throw Error('invalid');
  const counts={};for(const r of rows)counts[r.status]=(counts[r.status]??0)+1;
  return {status:'OBSERVED',total:100,counts};
 }catch{return {status:'UNKNOWN',total:null,counts:null};}
}
export function createServer({enabled=false,token=''}={}){
 if(enabled===true&&(typeof token!=='string'||!/^[a-f0-9]{64}$/.test(token)))throw Error('Configure a 32-byte hex bearer secret');
 const expected=Buffer.from('Bearer '+token);
 const s=http(async(req,res)=>{
  const reply=(status,obj)=>{if(res.writableEnded)return;res.writeHead(status,{'Cache-Control':'no-store','Content-Type':'application/json','X-Content-Type-Options':'nosniff'});res.end(obj===undefined?undefined:JSON.stringify(obj));};
  if(req.socket.remoteAddress!=='127.0.0.1')return reply(403,{error:'loopback only'});
  if(req.url!=='/mcp')return reply(404,{error:'not found'});
  if(req.headers.origin!==undefined)return reply(403,{error:'origin denied'});
  if(enabled!==true)return reply(503,{error:'disabled'});
  const supplied=Buffer.from(req.headers.authorization??'');
  if(supplied.length!==expected.length||!timingSafeEqual(supplied,expected)){res.setHeader('WWW-Authenticate','Bearer');return reply(401,{error:'unauthorized'});}
  if(req.method!=='POST'){res.setHeader('Allow','POST');return reply(405,{error:'method not supported'});}
  if(req.headers['mcp-protocol-version']!==protocol)return reply(400,{error:'unsupported protocol'});
  if(req.headers['content-type']?.split(';')[0].trim()!=='application/json')return reply(415,{error:'JSON required'});
  if(Number(req.headers['content-length'])>maxBody)return reply(413,{error:'body too large'});
  let body='',size=0;
  try{for await(const chunk of req){size+=chunk.length;if(size>maxBody){reply(413,{error:'body too large'});return;}body+=chunk.toString('utf8');}}catch{return reply(400,{error:'body read failed'});}
  let m;try{m=JSON.parse(body)}catch{return reply(400,{error:'invalid JSON'});}
  const id=plain(m)&&(typeof m.id==='string'||Number.isSafeInteger(m.id))?m.id:null;
  const fail=(code,message)=>reply(200,{jsonrpc:'2.0',id,error:{code,message}});
  const ok=result=>reply(200,{jsonrpc:'2.0',id,result});
  if(!plain(m)||m.jsonrpc!=='2.0'||typeof m.method!=='string')return fail(-32600,'Invalid request');
  if(!Object.hasOwn(m,'id')&&m.method==='notifications/initialized')return reply(202);
  if(id===null)return fail(-32600,'Invalid request ID');
  if(m.method==='initialize')return ok({protocolVersion:protocol,capabilities:{tools:{}},serverInfo:{name:'omega-gemini-readonly-http',version:'0.1.0'}});
  if(m.method==='ping')return ok({});
  if(m.method==='tools/list')return ok({tools:names.map(name=>({name,description:'Read-only OMEGA observation: '+name,inputSchema:{type:'object',properties:{},additionalProperties:false},annotations:{readOnlyHint:true,destructiveHint:false,openWorldHint:false}}))});
  if(m.method==='tools/call'){
   if(!authorize(m.params,true).allowed)return fail(-32602,'Tool denied');
   return ok({content:[{type:'text',text:JSON.stringify(observe(m.params.name))}]});
  }
  return fail(-32601,'Method not found');
 });
 s.requestTimeout=10000;s.headersTimeout=5000;s.maxConnections=32;
 return s;
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 const s=createServer({enabled:process.env.OMEGA_GEMINI_HTTP==='1',token:process.env.OMEGA_GEMINI_HTTP_TOKEN??''});
 s.listen(Number(process.env.PORT??8787),'127.0.0.1');
}
