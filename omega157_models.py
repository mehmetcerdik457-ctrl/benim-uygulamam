import urllib.request, urllib.error
import server

def choose(remote,key=None):
    if remote:
        if not key or not key.isascii() or not key.isprintable() or ' ' in key:
            raise SystemExit('xAI anahtarının biçimini kontrol et.')
        req=urllib.request.Request('https://api.x.ai/v1/models',headers={'Authorization':'Bearer '+key})
        field,attr,pattern='data','id',server.provider_registry.MODEL_ID
    else:
        req=urllib.request.Request('http://127.0.0.1:11434/api/tags')
        field,attr,pattern='models','name',server.provider_registry.LOCAL_ID
    try:
        rows=server._external_json(req).get(field)
    except urllib.error.HTTPError as exc:
        notes={401:'Anahtar kabul edilmedi.',403:'Erişim reddedildi.',429:'İstek sınırı aşıldı.'}
        raise SystemExit(f'HTTP {exc.code} '+notes.get(exc.code,'Model listesi alınamadı.')) from None
    except (OSError,RuntimeError,ValueError):
        raise SystemExit('xAI bağlantısı kurulamadı veya yanıt okunamadı.' if remote else 'Ollama yanıt vermedi. Yerel sunucuyu kontrol et.') from None
    if not isinstance(rows,list): raise SystemExit('Model listesi biçimi geçersiz.')
    ids=sorted({r[attr] for r in rows if isinstance(r,dict) and isinstance(r.get(attr),str)
                and pattern.fullmatch(r[attr]) and (remote or not server.provider_registry.CLOUD_TAG.search(r[attr]))})
    if not ids: raise SystemExit('Seçilebilir model bulunamadı.')
    for i,name in enumerate(ids,1): print(i,name)
    s=input('Sohbet modeli numarası (Enter ile çık): ').strip()
    if not s: raise SystemExit()
    if not s.isdecimal() or len(s)>6 or not 1<=int(s)<=len(ids): raise SystemExit('Geçersiz seçim.')
    return ids[int(s)-1]
