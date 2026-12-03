// Build a credential-free hosted console from the existing local console.
function renderPreview(h) {
  if(h.split("__OMEGA_STATUS_JSON__").length!==2) throw Error("status placeholder mismatch");
  h=h.replace("__OMEGA_STATUS_JSON__","null")
    .replace("Model, görev, hesaplama ve kabul kanıtları tek ekranda.","Kimliği doğrulanmış web önizlemesi · yerel hesaplama, görev taslağı ve sunucu sağlık kontrolü.")
    .replace('id="mode">Çevrimdışı','id="mode">Korumalı önizleme')
    .replace('id="accepted">—','id="accepted">Veri bağlı değil')
    .replace('id="production">—','id="production">KAPALI')
    .replace('<ul class="providers" id="providers"></ul>','<ul class="providers" id="providers"><li>Canlı model bağlantısı doğrulanmadı.</li></ul>')
    .replace("Resmî kabul dosyası; yeni yol haritasıyla otomatik eşleştirilmez.","Canlı kabul dosyası bu önizlemeye aktarılmadı.");
  const start=h.indexOf("<section><h2>İmzalı isteği yürüt</h2>"),end=h.indexOf("</section>",start);
  if(start<0||end<0)throw Error("missing signed UI");
  h=h.slice(0,start)+'<section><h2>Owner / Device güvenliği</h2><p>Yalnızca mevcut Owner ve Device tarafından çift imzalanmış JSON zarfı gönderilebilir. Özel anahtar yüklemeyin. Sunucu kayıtlı kimliği ve nonce değerini doğrular.</p><label for="signed-envelope">Çift imzalı sohbet zarfı (JSON)</label><input id="signed-envelope" type="file" accept=".json,application/json"><label><input type="checkbox" id="signed-consent"> İmzalı isteği ve varsa dış sağlayıcıya iletimini onaylıyorum</label><button id="send-signed">İmzalı sohbeti gönder</button><pre id="chat-answer" aria-live="polite">Owner/Device kaydı gerekli. Yanıt henüz yok.</pre><button id="health-check">Backend sağlık kontrolü</button><pre id="health-result" aria-live="polite">Kontrol edilmedi. Sağlık sonucu, model yetkisi değildir.</pre></section>'+h.slice(end+10);
  const j=h.indexOf("const live=location.protocol");if(j<0)throw Error("missing execution code");
  h=h.slice(0,j)+`
$('health-check').addEventListener('click',async()=>{
  $('health-check').disabled=true;
  $('health-result').textContent='Sunucu denetleniyor…';
  try {
    const response=await fetch('/api/health',{method:'GET',credentials:'same-origin',cache:'no-store',redirect:'error',signal:AbortSignal.timeout(25000)});
    const result=await response.json();
    $('health-result').textContent=response.ok&&result.status==='PASS'&&result.scope==='liveness-only'
      ?'PASS · HTTP '+result.upstreamStatus+' · Sunucu erişilebilir. Owner/model kabulü değil.'
      :'Sağlık kontrolü başarısız.';
  } catch { $('health-result').textContent='Sunucuya erişilemedi.'; }
  finally { $('health-check').disabled=false; }
});
$('send-signed').addEventListener('click',async()=>{
  const file=$('signed-envelope').files[0], out=$('chat-answer');
  if(!file||file.size>98304||!$('signed-consent').checked){out.textContent='Geçerli zarf ve açık onay gerekli.';return;}
  $('send-signed').disabled=true;out.textContent='İstek doğrulanıyor…';
  try{
    const r=await fetch('/api/owner-chat',{method:'POST',headers:{'Content-Type':'application/json'},body:await file.text(),credentials:'same-origin',cache:'no-store',redirect:'error',signal:AbortSignal.timeout(35000)});
    const data=await r.json();
    out.textContent=r.ok&&data.contract==='OMEGA-OWNER-API-V1'&&typeof data.text==='string' ? data.text : 'Sunucu reddetti: '+String(data.error||r.status);
  }catch{out.textContent='Geçersiz zarf veya bağlantı hatası.';}
  finally{$('send-signed').disabled=false;$('signed-consent').checked=false;$('signed-envelope').value='';}
});
</script></body></html>
`;
  if(h.includes("__OMEGA_STATUS_JSON__")||h.includes('id="envelope"')||h.includes("X-Omega-Owner-Proof")||h.includes("/api/v1/owner/chat"))throw Error("unsafe preview");
  return h;
}
module.exports={renderPreview};
