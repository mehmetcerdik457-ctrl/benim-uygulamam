import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {chromium} from 'playwright';

const browser = await chromium.launch({
  ...(process.env.CHROMIUM_EXECUTABLE ? {executablePath:process.env.CHROMIUM_EXECUTABLE} : {}),
});
try {
  const page = await browser.newPage({viewport:{width:320,height:650}});
  const requests = [];
  await page.route('**/*',async route=>{
    const path=new URL(route.request().url()).pathname;
    requests.push(path);
    if(path==='/local-model.html'||path==='/local-ui.mjs'){
      await route.fulfill({body:await readFile('.'+path),contentType:path.endsWith('.html')?'text/html':'text/javascript'});
    }else await route.abort();
  });
  await page.goto('http://127.0.0.1:8765/local-model.html');
  const lang=()=>page.locator('html').getAttribute('lang');
  assert.equal(await lang(),'tr');
  assert.equal(await page.getByRole('combobox',{name:'Dil / Language'}).count(),1,'Language selector is missing');
  const chooser=page.getByRole('combobox',{name:'Dil / Language'});
  await page.getByRole('textbox',{name:'Mesaj'}).fill('Yazılan mesaj korunur.');
  await chooser.focus();
  await chooser.press('ArrowDown');
  assert.equal(await lang(),'en');
  assert.equal(await page.title(),'OMEGA | Local model chat');
  assert.equal(await chooser.evaluate(el=>el===document.activeElement),true);
  assert.equal(await page.getByRole('textbox',{name:'Message'}).inputValue(),'Yazılan mesaj korunur.');
  await page.getByRole('button',{name:'Load model'}).press('Enter');
  assert.equal(await page.locator('#status').textContent(),'Download consent is required.');
  assert.equal(await page.getByRole('checkbox').isChecked(),false);
  assert.equal(await page.locator('#answer').textContent(),'No model response yet.');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await chooser.focus();
  await chooser.press('ArrowUp');
  assert.equal(await lang(),'tr');
  assert.equal(await page.locator('#status').textContent(),'İndirme onayı gerekli.');
  assert.deepEqual(requests.sort(),['/local-model.html','/local-ui.mjs']);
  console.log('OMEGA_LOCALE_PROOF PASS tr/en keyboard form-state denied-download 320px no-model-requests');
}finally{
  await browser.close();
}
