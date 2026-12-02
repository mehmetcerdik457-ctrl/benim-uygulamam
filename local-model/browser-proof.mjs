import {createServer} from 'node:http';import {readFile} from 'node:fs/promises';import {join} from 'node:path';import {chromium} from 'playwright';import assert from 'node:assert/strict';
async function waitForStatus(page, expected, pending, timeout) {
 const observed=await page.waitForFunction(({expected,pending})=>{
  const status=document.getElementById('status')?.textContent;
  return typeof status==='string' && (status===expected || !pending.includes(status)) ? status : false;
 },{expected,pending},{timeout});
 const status=await observed.jsonValue();
 assert.equal(status,expected,'Browser model did not reach required state');
}
function requestOrigin(url){try{return new URL(url).origin}catch{return 'unknown'}}
const mime={html:'text/html',mjs:'text/javascript',js:'text/javascript',wasm:'application/wasm'};
const csp="default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'unsafe-inline'; worker-src 'self'; connect-src 'self' https://huggingface.co https://*.huggingface.co https://*.hf.co https://*.xethub.hf.co; base-uri 'none'; form-action 'none'";
const server=createServer(async(req,res)=>{try{const pathname=new URL(req.url,'http://localhost').pathname;if(!/^\/(?:local-model\.html|local-ui\.mjs|local-worker\.mjs|runtime\/[A-Za-z0-9_.-]+)$/.test(pathname))throw Error();const file=await readFile(join('public',pathname.slice(1)));res.writeHead(200,{'Content-Type':mime[pathname.split('.').at(-1)]||'application/octet-stream','Content-Security-Policy':csp});res.end(file)}catch{res.writeHead(404);res.end()}});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const browser=await chromium.launch({headless:true});
try{
 const page=await browser.newPage();const external=[], diagnostics=[];
 const context=page.context();
 const record=x=>{if(diagnostics.length<30)diagnostics.push(x)};
 context.on('request',r=>{if(requestOrigin(r.url())!=='http://127.0.0.1:'+server.address().port)external.push({method:r.method()})});
 context.on('requestfailed',r=>record({type:'requestfailed',origin:requestOrigin(r.url()),resource:r.resourceType()}));
 context.on('response',r=>{if(r.status()>=400)record({type:'http_error',origin:requestOrigin(r.url()),status:r.status()})});
 page.on('pageerror',()=>record({type:'pageerror'}));
 page.on('console',m=>{if(m.type()==='error')record({type:'console_error'})});
 try{
 await page.goto('http://127.0.0.1:'+server.address().port+'/local-model.html');
 await page.click('#load');assert.match(await page.textContent('#status'),/onayı/);
 await page.check('#download-consent');await page.click('#load');
 await waitForStatus(page,'Yerel model hazır.',['Model dosyaları yükleniyor…'],240000);
 const before=external.length;
 await page.fill('#prompt','What is the capital of France? Answer with the city name.');
 await page.click('#send');
 await waitForStatus(page,'Yerel çıkarım tamamlandı.',['Cihaz üzerinde yanıt üretiliyor…'],90000);
 const answer=await page.textContent('#answer');assert.match(answer,/\bParis\b/i);
 assert.equal(external.length,before,'Inference made a new external request');
 assert.ok(external.every(x=>x.method==='GET'),'External non-GET request');
 await page.click('#stop');assert.equal(await page.locator('#send').isDisabled(),true);
 console.log('OMEGA_BROWSER_LOCAL_MODEL_EVIDENCE '+JSON.stringify({answer,externalModelAssetGets:before,externalRequestsDuringInference:external.length-before,consent:true,stop:true}));
 }catch(error){
  const status=await page.textContent('#status').catch(()=>null);
  const known=['Model yüklenmedi.','İndirme onayı gerekli.','Model dosyaları yükleniyor…','Yerel model hazır.','Yerel çıkarım tamamlandı.','Cihaz üzerinde yanıt üretiliyor…','Model çalıştırılamadı. Bellek ve ağ durumunu kontrol edin.','Tarayıcı modeli desteklemiyor.','Model çalışma ortamı başlatılamadı.','Yükleme zaman sınırına ulaştı.','Çıkarım zaman sınırına ulaştı.','Yerel model durduruldu.'];
  console.error('OMEGA_BROWSER_FAILURE_DIAGNOSTICS '+JSON.stringify({status:known.includes(status)?status:'UNKNOWN',events:diagnostics}));
  throw error;
 }
}finally{await browser.close();await new Promise(r=>server.close(r));}
