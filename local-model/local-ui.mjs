const $=id=>document.getElementById(id);let worker=null,ready=false,timer=null;
const messages={
 unloaded:['Model yüklenmedi.','Model not loaded.'],
 consent:['İndirme onayı gerekli.','Download consent is required.'],
 loading:['Model dosyaları yükleniyor…','Loading model files…'],
 unsupported:['Tarayıcı modeli desteklemiyor.','This browser does not support the model.'],
 loadTimeout:['Yükleme zaman sınırına ulaştı.','Model loading timed out.'],
 workerError:['Model çalışma ortamı başlatılamadı.','The model runtime could not start.'],
 ready:['Yerel model hazır.','Local model ready.'],
 done:['Yerel çıkarım tamamlandı.','Local inference completed.'],
 modelError:['Model çalıştırılamadı. Bellek ve ağ durumunu kontrol edin.','The model could not run. Check memory and network availability.'],
 generating:['Cihaz üzerinde yanıt üretiliyor…','Generating a response on this device…'],
 answerTimeout:['Çıkarım zaman sınırına ulaştı.','Inference timed out.'],
 stopped:['Yerel model durduruldu.','Local model stopped.'],
 noAnswer:['Henüz model yanıtı yok.','No model response yet.'],
 progress:['Çıkarım sürüyor…','Inference in progress…'],
};
let language='tr', statusKey='unloaded', answerKey='noAnswer';
const labels=[...document.querySelectorAll('[data-en]')].map(node=>[node,node.textContent,node.dataset.en]);
const translated=key=>messages[key][language==='en'?1:0];
function state(key){statusKey=key;$('status').textContent=translated(key)}
$('language').addEventListener('change',event=>{
 language=event.target.value==='en'?'en':'tr';
 document.documentElement.lang=language;
 document.title=language==='en'?'OMEGA | Local model chat':'OMEGA | Yerel model sohbeti';
 for(const [node,tr,en] of labels)node.textContent=language==='en'?en:tr;
 state(statusKey);
 if(answerKey)$('answer').textContent=translated(answerKey);
});
function disableWithFocus(id,fallback){
 const control=$(id);
 if(document.activeElement===control)$(fallback).focus({preventScroll:true});
 control.disabled=true;
}
function stop(s){
 clearTimeout(timer);timer=null;worker?.terminate();worker=null;ready=false;
 $('load').disabled=false;
 disableWithFocus('send','load');
 disableWithFocus('stop','load');
 state(s);
}
$('load').addEventListener('click',()=>{
 if(!$('download-consent').checked){state('consent');return;}
 if(worker)return;
 $('stop').disabled=false;disableWithFocus('load','stop');state('loading');
 try{worker=new Worker('/local-worker.mjs',{type:'module'});}catch{stop('unsupported');return;}
 timer=setTimeout(()=>stop('loadTimeout'),240000);
 worker.onerror=(event)=>{console.error('OMEGA worker error',event.message);stop('workerError');};
 worker.onmessage=({data})=>{
  clearTimeout(timer);timer=null;
  if(data.kind==='ready'){ready=true;state('ready');$('send').disabled=false}
  else if(data.kind==='answer'){state('done');answerKey=null;$('answer').textContent=data.answer;$('send').disabled=false}
  else{stop('modelError')}
 };
 worker.postMessage({kind:'load'});
});
$('send').addEventListener('click',()=>{
 const prompt=$('prompt').value.trim();if(!ready||!worker||!prompt||prompt.length>1000)return;
 disableWithFocus('send','stop');state('generating');answerKey='progress';$('answer').textContent=translated(answerKey);
 timer=setTimeout(()=>stop('answerTimeout'),90000);
 worker.postMessage({kind:'chat',prompt});
});
$('stop').addEventListener('click',()=>stop('stopped'));
