// No server-side signing, secret transfer, implicit enrollment or arbitrary destination.
const KEYS=['X-Omega-Owner-Id','X-Omega-Device-Id','X-Omega-Timestamp','X-Omega-Nonce','X-Omega-Owner-Proof','X-Omega-Device-Proof'];
const ERRORS=new Set(['OWNER_IDENTITY_NOT_PROVISIONED','OWNER_AUTH_STORE_UNAVAILABLE','OWNER_AUTH_DENIED','OWNER_AUTH_REQUIRED','OWNER_AUTH_EXPIRED','OWNER_IDENTITY_DENIED','OWNER_AUTH_REPLAY_OR_STORAGE_DENIED','EXTERNAL_CONSENT_REQUIRED','PROVIDER_NOT_CONFIGURED','LOCAL_MODEL_NOT_CONFIGURED','RESEARCH_NOT_CONFIGURED','PUBLIC_QUERY_REQUIRED','PROVIDER_DENIED','UPSTREAM_PROVIDER_ERROR','UPSTREAM_TIMEOUT','RATE_LIMITED','MESSAGE_DENIED','ATTACHMENTS_DENIED','EXTERNAL_ATTACHMENTS_DENIED','LOCAL_ATTACHMENTS_DENIED']);
function parseEnvelope(value){
  if(typeof value==='string'){if(Buffer.byteLength(value)>98304)throw Error();value=JSON.parse(value);}
  if(!value||Object.keys(value).sort().join(',')!=='body,headers'||typeof value.body!=='string'||!value.headers||typeof value.headers!=='object')throw Error();
  const size=Buffer.byteLength(value.body,'utf8');if(size<1||size>65536||Object.keys(value.headers).sort().join(',')!==KEYS.slice().sort().join(','))throw Error();
  const h=value.headers;
  const rules=[/^[A-Za-z0-9_-]{1,64}$/,/^[a-f0-9]{64}$/,/^[0-9]{10}$/,/^[a-f0-9]{32,64}$/,/^[A-Za-z0-9_-]{1,512}$/,/^[A-Za-z0-9_-]{1,512}$/];
  if(!KEYS.every((k,i)=>typeof h[k]==='string'&&rules[i].test(h[k])))throw Error();
  const body=JSON.parse(value.body);
  if(!body||!['local','auto','openai','gemini','anthropic','deepseek','research'].includes(body.provider)||typeof body.message!=='string'||!body.message.trim()||body.message.length>30000||!Array.isArray(body.attachments)||body.attachments.length!==0)throw Error();
  if(body.provider!=='local'&&body.allow_external!==true)throw Error();
  if(body.provider==='research'&&(body.public_query!==true||body.message.length>300))throw Error();
  return {body:value.body,headers:Object.fromEntries(KEYS.map(k=>[k,h[k]]))};
}
async function handler(req,res){
  res.setHeader('Cache-Control','no-store');res.setHeader('X-Content-Type-Options','nosniff');
  if(req.method!=='POST'){res.setHeader('Allow','POST');return res.status(405).json({error:'METHOD_NOT_ALLOWED'});}
  if(!req.headers['content-type']?.toLowerCase().startsWith('application/json'))return res.status(415).json({error:'INVALID_CONTENT_TYPE'});
  if(req.headers.origin!=='https://'+req.headers.host)return res.status(403).json({error:'ORIGIN_DENIED'});
  let envelope;try{envelope=parseEnvelope(req.body)}catch{return res.status(400).json({error:'INVALID_SIGNED_ENVELOPE'});}
  try{
    const r=await fetch('https://omega-signed-backend.onrender.com/api/v1/owner/chat',{method:'POST',headers:{'Content-Type':'application/json',...envelope.headers},body:envelope.body,redirect:'error',cache:'no-store',signal:AbortSignal.timeout(28000)});
    const reader=r.body.getReader(),decoder=new TextDecoder();let raw='',size=0;
    try{while(true){const p=await reader.read();if(p.done)break;size+=p.value.byteLength;if(size>131072){await reader.cancel();throw Error();}raw+=decoder.decode(p.value,{stream:true});}raw+=decoder.decode();}finally{reader.releaseLock();}
    const out=JSON.parse(raw);
    if(r.ok&&out.contract==='OMEGA-OWNER-API-V1'&&typeof out.text==='string')return res.status(200).json({text:out.text,provider:out.provider,model:out.model,contract:out.contract,request_id:out.request_id,sources:out.provider==='research'?out.sources:undefined});
    return res.status([400,403,409,413,429,502,503,504].includes(r.status)?r.status:502).json({error:ERRORS.has(out.error)?out.error:'UPSTREAM_DENIED'});
  }catch{return res.status(502).json({error:'UPSTREAM_UNAVAILABLE'});}
}
module.exports=handler;module.exports.parseEnvelope=parseEnvelope;
