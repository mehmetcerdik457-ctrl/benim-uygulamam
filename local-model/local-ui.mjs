const $=id=>document.getElementById(id);let worker=null,ready=false,timer=null;
function state(s){$('status').textContent=s}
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
 if(!$('download-consent').checked){state('İndirme onayı gerekli.');return;}
 if(worker)return;
 $('stop').disabled=false;disableWithFocus('load','stop');state('Model dosyaları yükleniyor…');
 try{worker=new Worker('/local-worker.mjs',{type:'module'});}catch{stop('Tarayıcı modeli desteklemiyor.');return;}
 timer=setTimeout(()=>stop('Yükleme zaman sınırına ulaştı.'),240000);
 worker.onerror=(event)=>{console.error('OMEGA worker error',event.message);stop('Model çalışma ortamı başlatılamadı.');};
 worker.onmessage=({data})=>{
  clearTimeout(timer);timer=null;
  if(data.kind==='ready'){ready=true;state('Yerel model hazır.');$('send').disabled=false}
  else if(data.kind==='answer'){state('Yerel çıkarım tamamlandı.');$('answer').textContent=data.answer;$('send').disabled=false}
  else{stop('Model çalıştırılamadı. Bellek ve ağ durumunu kontrol edin.')}
 };
 worker.postMessage({kind:'load'});
});
$('send').addEventListener('click',()=>{
 const prompt=$('prompt').value.trim();if(!ready||!worker||!prompt||prompt.length>1000)return;
 disableWithFocus('send','stop');state('Cihaz üzerinde yanıt üretiliyor…');$('answer').textContent='Çıkarım sürüyor…';
 timer=setTimeout(()=>stop('Çıkarım zaman sınırına ulaştı.'),90000);
 worker.postMessage({kind:'chat',prompt});
});
$('stop').addEventListener('click',()=>stop('Yerel model durduruldu.'));
