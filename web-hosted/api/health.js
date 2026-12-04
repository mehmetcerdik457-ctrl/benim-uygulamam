// Fixed-destination, GET-only liveness probe; never forwards identity or request content.
module.exports=async function handler(req,res){
  res.setHeader('Cache-Control','no-store');
  res.setHeader('X-Content-Type-Options','nosniff');
  if(req.method!=='GET'){res.setHeader('Allow','GET');return res.status(405).json({error:'METHOD_NOT_ALLOWED'});}
  try{
    const upstream=await fetch('https://omega-signed-backend.onrender.com/api/health',{method:'GET',redirect:'error',cache:'no-store',signal:AbortSignal.timeout(20000)});
    const type = upstream.headers.get('content-type') || '';
    const mediaType = type.split(';', 1)[0].trim().toLowerCase();
    const length = upstream.headers.get('content-length');
    if (upstream.status !== 200 || mediaType !== 'application/json' || Number(length) > 4096) {
      throw new Error('UNAVAILABLE');
    }
    const reader=upstream.body.getReader();const decoder=new TextDecoder();let bytes=0,raw='';
    try{while(true){const part=await reader.read();if(part.done)break;bytes+=part.value.byteLength;if(bytes>4096){await reader.cancel();throw Error('UNAVAILABLE');}raw+=decoder.decode(part.value,{stream:true});}raw+=decoder.decode();}finally{reader.releaseLock();}
    const body=JSON.parse(raw);
    if(body.status!=='PASS'||body.scope!=='liveness-only')throw Error('UNAVAILABLE');
    return res.status(200).json({status:'PASS',scope:'liveness-only',upstreamStatus:upstream.status});
  }catch{return res.status(503).json({status:'UNAVAILABLE',scope:'liveness-only'});}
};
