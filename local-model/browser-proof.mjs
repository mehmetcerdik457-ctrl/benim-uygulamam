import {createServer} from 'node:http';import {mkdir, readFile, writeFile} from 'node:fs/promises';import {join} from 'node:path';import {chromium} from 'playwright';import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {model, revision, verifyModelAssets} from './model-assets.mjs';
await verifyModelAssets('public/models');
async function requireState(page, expected, pending, timeout) {
 const statusHandle=await page.waitForFunction(({expected,pending})=>{
  const value=document.getElementById('status')?.textContent;
  return typeof value==='string' && (value===expected || value!==pending) ? value : false;
 },{expected,pending},{timeout});
 try {
  const value=await statusHandle.jsonValue();
  assert.equal(value===expected,true,'Browser UI entered a terminal state before reaching the expected model state');
 } finally {await statusHandle.dispose();}
}
const mime={html:'text/html',mjs:'text/javascript',js:'text/javascript',wasm:'application/wasm',json:'application/json',txt:'text/plain',onnx:'application/octet-stream'};
const csp="default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'unsafe-inline'; worker-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'";
const server=createServer(async(req,res)=>{try{const pathname=new URL(req.url,'http://localhost').pathname;if(!/^\/(?:local-model\.html|local-ui\.mjs|local-worker\.mjs|runtime\/[A-Za-z0-9_.-]+|models\/onnx-community\/SmolLM2-135M-Instruct-ONNX-MHA\/(?:[A-Za-z0-9_.-]+|onnx\/model_q4\.onnx))$/.test(pathname))throw Error();const file=await readFile(join('public',pathname.slice(1)));console.log('LOCAL_ASSET',pathname,file.length);res.writeHead(200,{'Content-Type':mime[pathname.split('.').at(-1)]||'application/octet-stream','Content-Security-Policy':csp});res.end(file)}catch(e){console.log('LOCAL_ASSET_MISSING',req.url,e.message);res.writeHead(404);res.end()}});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
let browser;
try{
 browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_EXECUTABLE ? {executablePath:process.env.CHROMIUM_EXECUTABLE} : {})});
 const page=await browser.newPage();const external=[],diagnostics=[];
 const origin='http://127.0.0.1:'+server.address().port;
 const record=event=>{if(diagnostics.length<30)diagnostics.push(event)};
 page.on('console',m=>{if(m.type()==='error')record({type:'console_error'})});
 page.on('pageerror',()=>record({type:'page_error'}));
 page.context().on('response',r=>{if(r.status()>=400)record({type:'http_error',status:r.status()})});
 page.context().on('requestfailed',()=>record({type:'request_failed'}));
 page.context().on('request',r=>{if(new URL(r.url()).origin!==origin)external.push(true)});
 try {
 await page.goto('http://127.0.0.1:'+server.address().port+'/local-model.html');
 const activeId = () => page.evaluate(() => document.activeElement.id);
 const keyboardActivate = async (id) => {
  await page.locator('#'+id).focus();
  await page.keyboard.press('Enter');
 };
 await keyboardActivate('load');
 assert.match(await page.textContent('#status'),/onayı/);
 assert.equal(await activeId(),'load','Consent denial must leave keyboard focus on load');
 await page.check('#download-consent');
 await keyboardActivate('load');
 assert.equal(await activeId(),'stop','Load must move focus to the enabled stop control');
 await requireState(page,'Yerel model hazır.','Model dosyaları yükleniyor…',250000);
 const before=external.length;
 await page.fill('#prompt','What is the capital of France? Answer with the city name.');
 await keyboardActivate('send');
 assert.equal(await activeId(),'stop','Send must leave a usable keyboard control focused');
 await requireState(page,'Yerel çıkarım tamamlandı.','Cihaz üzerinde yanıt üretiliyor…',90000);
 const answer=await page.textContent('#answer');assert.match(answer,/\bParis\b/i);
 assert.equal(external.length,before,'Inference made a new external request');
 assert.equal(external.length,0,'Model page must not contact external origins');
 await keyboardActivate('stop');
 assert.equal(await page.locator('#send').isDisabled(),true);
 assert.equal(await activeId(),'load','Stop must return keyboard focus to load');
 const evidence={model,revision,runtime:'browser_wasm',answer,externalModelAssetGets:before,externalRequestsDuringInference:external.length-before,consent:true,stop:true,keyboardFocus:true};
 await verifyModelAssets('public/models');
 await mkdir('evidence',{recursive:true});
 const payload=JSON.stringify(evidence,null,2)+'\n';
 await writeFile('evidence/browser-local-model.json',payload);
 await writeFile('evidence/BROWSER-SHA256SUMS.txt',createHash('sha256').update(payload).digest('hex')+'  browser-local-model.json\n');
 console.log('OMEGA_BROWSER_LOCAL_MODEL_EVIDENCE '+JSON.stringify(evidence));
 } catch (error) {
  console.error('OMEGA_BROWSER_FAILURE_DIAGNOSTICS '+JSON.stringify(diagnostics));
  throw error;
 }
}finally{await browser?.close();await new Promise(r=>server.close(r));}
