// One provider decision, one local tool call, no private tool result uploaded.
const tasks=['omega_health','omega_acceptance_summary','device_connection_count'];
const plain=x=>x!==null&&typeof x==='object'&&Object.getPrototypeOf(x)===Object.prototype;
export async function runBridge({enabled=false,apiKey='',model='',token='',port=8787,task='omega_health',fetchImpl=globalThis.fetch}={}){
 if(enabled!==true)return {status:'DISABLED'};
 if(!apiKey||!model||!token)return {status:'NOT_CONFIGURED'};
 if(typeof apiKey!=='string'||typeof model!=='string'||!/^gemini-[a-z0-9][a-z0-9.-]{0,100}$/.test(model)||typeof token!=='string'||!/^[a-f0-9]{64}$/.test(token)||!Number.isInteger(port)||port<1||port>65535||!tasks.includes(task))return {status:'INVALID_CONFIG'};
 const body={model,store:false,input:'Call the provided read-only observation function exactly once, with no arguments.',tools:[{type:'function',name:task,description:'Read-only observation; no parameters.',parameters:{type:'object',properties:{}}}],generation_config:{max_output_tokens:512}};
 let response;
 try{response=await fetchImpl('https://generativelanguage.googleapis.com/v1beta/interactions',{method:'POST',headers:{'x-goog-api-key':apiKey,'Content-Type':'application/json'},body:JSON.stringify(body),redirect:'error',signal:AbortSignal.timeout(20000)});}catch{return {status:'PROVIDER_NETWORK_ERROR'};}
 if(!response.ok)return {status:'PROVIDER_HTTP_ERROR',httpStatus:response.status};
 let output;try{output=await response.json();}catch{return {status:'INVALID_PROVIDER_RESPONSE'};}
 if(!Array.isArray(output?.steps))return {status:'INVALID_PROVIDER_RESPONSE'};
 const calls=output.steps.filter(s=>s?.type==='function_call');
 if(calls.length!==1||calls[0].name!==task||!plain(calls[0].arguments)||Object.keys(calls[0].arguments).length!==0)return {status:'MODEL_CALL_DENIED'};
 try{response=await fetchImpl('http://127.0.0.1:'+port+'/mcp',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json',Accept:'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'},body:JSON.stringify({jsonrpc:'2.0',id:1,method:'tools/call',params:{name:task,arguments:{}}}),redirect:'error',signal:AbortSignal.timeout(5000)});}catch{return {status:'LOCAL_NETWORK_ERROR'};}
 if(!response.ok)return {status:'LOCAL_HTTP_ERROR',httpStatus:response.status};
 try{const rpc=await response.json();if(rpc.jsonrpc!=='2.0'||rpc.id!==1||rpc.error||rpc.result?.isError||rpc.result?.content?.length!==1||rpc.result.content[0].type!=='text')return {status:'LOCAL_RPC_ERROR'};const result=JSON.parse(rpc.result.content[0].text);if(!plain(result))return {status:'LOCAL_RPC_ERROR'};return {status:'OK',tool:task,result};}catch{return {status:'LOCAL_RPC_ERROR'};}
}
