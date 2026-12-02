const MODEL='onnx-community/SmolLM2-135M-Instruct-ONNX-MHA', REVISION='5b6682c7c9df18f004bfb7e635cba3f3d98537d8';
let model=null,busy=false;
self.onmessage=async({data})=>{
 if(busy)return;
 busy=true;
 try{
  if(data?.kind==='load'&&!model){
   const {pipeline,env}=await import('/runtime/transformers.web.min.js');
   env.allowLocalModels=true;env.allowRemoteModels=false;env.localModelPath='/models/';
   env.backends.onnx.wasm.wasmPaths=new URL('/runtime/',self.location.origin).href;
   env.backends.onnx.wasm.numThreads=1;env.backends.onnx.wasm.proxy=false;
   model=await pipeline('text-generation',MODEL,{revision:REVISION,dtype:'q4',device:'wasm'});
   env.allowRemoteModels=false;
   self.postMessage({kind:'ready'});
  }else if(data?.kind==='chat'&&model&&typeof data.prompt==='string'&&data.prompt.trim()&&data.prompt.length<=1000){
   const result=await model([{role:'user',content:data.prompt}],{max_new_tokens:48,do_sample:false,return_full_text:false});
   const out=result?.[0]?.generated_text;
   const answer=(typeof out==='string'?out:out?.at(-1)?.content)?.trim();
   if(!answer||answer===data.prompt)throw Error('NO_OUTPUT');
   self.postMessage({kind:'answer',answer});
  }else throw Error('INVALID_STATE');
 }catch(e){console.error('OMEGA model runtime:',e?.name,e?.message);self.postMessage({kind:'error'});}finally{busy=false;}
};