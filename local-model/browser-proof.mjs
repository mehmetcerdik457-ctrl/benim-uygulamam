import {createServer} from 'node:http';import {readFile} from 'node:fs/promises';import {join} from 'node:path';import {chromium} from 'playwright';import assert from 'node:assert/strict';
const mime={html:'text/html',mjs:'text/javascript',js:'text/javascript',wasm:'application/wasm',json:'application/json',txt:'text/plain',onnx:'application/octet-stream'};
const csp="default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'unsafe-inline'; worker-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'";
const server=createServer(async(req,res)=>{try{const pathname=new URL(req.url,'http://localhost').pathname;if(!/^\/(?:local-model\.html|local-ui\.mjs|local-worker\.mjs|runtime\/[A-Za-z0-9_.-]+|models\/onnx-community\/SmolLM2-135M-Instruct-ONNX-MHA\/(?:[A-Za-z0-9_.-]+|onnx\/model_q4\.onnx))$/.test(pathname))throw Error();const file=await readFile(join('public',pathname.slice(1)));console.log('LOCAL_ASSET',pathname,file.length);res.writeHead(200,{'Content-Type':mime[pathname.split('.').at(-1)]||'application/octet-stream','Content-Security-Policy':csp});res.end(file)}catch(e){console.log('LOCAL_ASSET_MISSING',req.url,e.message);res.writeHead(404);res.end()}});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const browser=await chromium.launch({headless:true});
try{
 const page=await browser.newPage();const external=[];
 page.on('console',m=>{if(m.type()==='error'||m.type()==='warning')console.log('BROWSER',m.type(),m.text().slice(0,500))});
 page.on('pageerror',e=>console.log('BROWSER_PAGE_ERROR',e.message));
 page.on('worker',w=>console.log('WORKER_CREATED',w.url()));
 page.context().on('response',r=>{if(r.status()>=400)console.log('BROWSER_HTTP_ERROR',r.status(),new URL(r.url()).pathname)});
 page.context().on('requestfailed',r=>console.log('BROWSER_REQUEST_FAILED',new URL(r.url()).pathname,r.failure()?.errorText));
 page.context().on('request',r=>{if(!r.url().startsWith('http://127.0.0.1:'))external.push({method:r.method(),url:r.url()})});
 await page.goto('http://127.0.0.1:'+server.address().port+'/local-model.html');
 await page.click('#load');assert.match(await page.textContent('#status'),/onayı/);
 await page.check('#download-consent');await page.click('#load');
 await page.waitForFunction(()=>document.getElementById('status').textContent==='Yerel model hazır.'||!document.getElementById('load').disabled,{},{timeout:250000});
 assert.equal(await page.textContent('#status'),'Yerel model hazır.');
 const before=external.length;
 await page.fill('#prompt','What is the capital of France? Answer with the city name.');
 await page.click('#send');
 await page.waitForFunction(()=>document.getElementById('status').textContent==='Yerel çıkarım tamamlandı.',{},{timeout:90000});
 const answer=await page.textContent('#answer');assert.match(answer,/\bParis\b/i);
 assert.equal(external.length,before,'Inference made a new external request');
 assert.equal(external.length,0,'Model page must not contact external origins');
 await page.click('#stop');assert.equal(await page.locator('#send').isDisabled(),true);
 console.log('OMEGA_BROWSER_LOCAL_MODEL_EVIDENCE '+JSON.stringify({answer,externalModelAssetGets:before,externalRequestsDuringInference:external.length-before,consent:true,stop:true}));
}finally{await browser.close();await new Promise(r=>server.close(r));}
