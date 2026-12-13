import {randomBytes} from 'node:crypto';
import {createServer} from './readonly-http.mjs';
import {runBridge} from './gemini-bridge.mjs';
const env=process.env;
const key=env.GEMINI_API_KEY||env.GOOGLE_API_KEY||'';
const model=env.OMEGA_GEMINI_MODEL||'';
const mode=process.argv[2]||'--preflight';
const validModel=/^gemini-[a-z0-9][a-z0-9.-]{0,100}$/.test(model);
function finish(status,code=0,extra={}){
 console.log(JSON.stringify({status,mode,providerVerified:false,deviceVerified:false,...extra}));
 process.exitCode=code;
}
async function main(){
 if(process.argv.length>3||!['--preflight','--local','--model-check','--live'].includes(mode))return finish('INVALID_MODE',2);
 if(mode==='--preflight')return finish('PREFLIGHT',0,{keyConfigured:!!key,modelConfigured:validModel,liveAuthorized:env.OMEGA_GEMINI_ALLOW_LIVE==='1'});
 if(mode==='--live'&&env.OMEGA_GEMINI_ALLOW_LIVE!=='1')return finish('LIVE_NOT_AUTHORIZED',2);
 if(mode!=='--local'&&(!key||!validModel))return finish('NOT_CONFIGURED',2);
 if(mode==='--model-check'){
  const r=await fetch('https://generativelanguage.googleapis.com/v1beta/models/'+model,{headers:{'x-goog-api-key':key},redirect:'error',signal:AbortSignal.timeout(10000)});
  if(!r.ok)return finish('MODEL_HTTP_ERROR',1,{httpStatus:r.status});
  const data=await r.json();
  if(data?.name!=='models/'+model)return finish('INVALID_MODEL_RESPONSE',1);
  return finish('MODEL_VISIBLE',0,{providerVerified:true,generationVerified:false});
 }
 const token=randomBytes(32).toString('hex');
 const server=createServer({enabled:true,token});
 await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});
 try{
  const port=server.address().port;
  if(mode==='--local'){
   const r=await fetch('http://127.0.0.1:'+port+'/mcp',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','MCP-Protocol-Version':'2025-11-25',Accept:'application/json, text/event-stream'},body:JSON.stringify({jsonrpc:'2.0',id:1,method:'tools/call',params:{name:'omega_health',arguments:{}}}),signal:AbortSignal.timeout(5000)});
   if(!r.ok)return finish('LOCAL_HTTP_ERROR',1,{httpStatus:r.status});
   const rpc=await r.json();const result=JSON.parse(rpc.result?.content?.[0]?.text||'null');
   if(rpc.id!==1||rpc.error||result?.status!=='OK'||result?.transport!=='http-loopback')return finish('LOCAL_RPC_ERROR',1);
   return finish('LOCAL_PASS');
  }
  const result=await runBridge({enabled:true,apiKey:key,model,token,port,task:'omega_health'});
  return result.status==='OK'&&result.result?.status==='OK'&&result.result?.transport==='http-loopback'?finish('LIVE_PASS',0,{providerVerified:true}):finish('LIVE_FAILED',1,{bridgeStatus:result.status,httpStatus:result.httpStatus});
 }finally{await new Promise(resolve=>{server.close(resolve);server.closeAllConnections();});}
}
try{await main();}catch{finish('EXECUTION_ERROR',1);}
