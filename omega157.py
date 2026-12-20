"""Local OMEGA client. Session keys never leave this process."""
import argparse, base64, getpass, hashlib, json, os, sys, tempfile, threading, time, uuid
import urllib.request, urllib.error
from pathlib import Path
root=Path(__file__).resolve().parent
parser=argparse.ArgumentParser()
parser.add_argument('mode',choices=['kontrol','ara','grok','yerel'],nargs='?',default='kontrol')
parser.add_argument('query',nargs='?')
args=parser.parse_args()
if args.mode=='ara':
    query=(args.query or input('Aranacak metin: ')).strip().casefold()
    if not query: sys.exit('Boş arama')
    hits=0
    for p in sorted((root/'backend').rglob('*.py')):
        for i,line in enumerate(p.read_text(encoding='utf8').splitlines(),1):
            if query in line.casefold():
                print(f'{p.relative_to(root)}:{i}  {line.strip()[:160]}')
                hits+=1
    print(f'{hits} eşleşen satır')
    sys.exit()
sys.path.insert(0,str(root/'backend'))
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
import server, owner_auth_v1 as auth
from omega157_models import choose
from http.server import ThreadingHTTPServer
def b64(b): return base64.urlsafe_b64encode(b).decode().rstrip('=')
def der(k): return k.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
def sign(k,msg): return b64(k.sign(msg,ec.ECDSA(hashes.SHA256())))
class Handler(server.Handler):
    def log_message(self,*a): pass
    def do_GET(self):
        if self.path=='/api/health': return super().do_GET()
        self.send_error(404)
    def do_POST(self):
        if self.path==auth.PATH: return super().do_POST()
        self.send_error(404)
def run(folder):
    owner,device=[ec.generate_private_key(ec.SECP256R1()) for _ in range(2)]
    oid='session-'+uuid.uuid4().hex
    did=hashlib.sha256(der(device)).hexdigest()
    os.environ.update(OMEGA_OWNER_ID=oid,OMEGA_DEVICE_ID=did,OMEGA_OWNER_PUBLIC_DER_B64=b64(der(owner)),
        OMEGA_DEVICE_PUBLIC_DER_B64=b64(der(device)),OMEGA_NONCE_DB=str(Path(folder).resolve()/'nonce.db'))
    if args.mode=='grok':
        if not os.getenv('XAI_API_KEY'):
            if not sys.stdin.isatty(): sys.exit('Gizli giriş için terminal gerekiyor')
            os.environ['XAI_API_KEY']=getpass.getpass('xAI anahtarı (gizli): ').strip()
        os.environ['OMEGA_EXTERNAL_PROVIDERS']='grok'
        if not os.getenv('GROK_MODEL'):
            os.environ['GROK_MODEL']=choose(True,os.environ['XAI_API_KEY'])
        if not server.provider_registry.external_config('grok'): sys.exit('Model veya anahtar eksik/geçersiz')
    if args.mode=='yerel':
        os.environ['OMEGA_LOCAL_ENABLED']='true'
        if not os.getenv('OMEGA_LOCAL_MODEL'): os.environ['OMEGA_LOCAL_MODEL']=choose(False)
        if not server.provider_registry.local_model(): sys.exit('Yerel model adı geçersiz')
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as http:
        threading.Thread(target=http.serve_forever,daemon=True).start()
        base=f'http://127.0.0.1:{http.server_port}'
        local=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def ask(msg,consent,provider):
            raw=json.dumps(dict(message=msg,provider=provider,allow_external=consent)).encode()
            ts,nonce=str(int(time.time())),uuid.uuid4().hex
            proof=auth.canonical('POST',auth.PATH,raw,ts,nonce,oid,did)
            headers={'Content-Type':'application/json','X-Omega-Owner-Id':oid,'X-Omega-Device-Id':did,
                'X-Omega-Timestamp':ts,'X-Omega-Nonce':nonce,'X-Omega-Owner-Proof':sign(owner,proof),
                'X-Omega-Device-Proof':sign(device,proof)}
            try: r=local.open(urllib.request.Request(base+auth.PATH,raw,headers),timeout=120)
            except urllib.error.HTTPError as e: r=e
            with r:
                data=json.load(r)
                return r.status,data.get('error') or data.get('text')
        try:
            with local.open(base+'/api/health',timeout=5) as r: print('HTTP',r.status,'/api/health')
            if args.mode=='kontrol':
                print('xAI anahtarı mevcut:',bool(os.getenv('XAI_API_KEY')))
                print('Grok modeli mevcut:',bool(os.getenv('GROK_MODEL')))
                os.environ.pop('XAI_API_KEY',None)
                os.environ['OMEGA_EXTERNAL_PROVIDERS']='grok'
                for allow,expected in [(False,403),(True,503)]:
                    code,result=ask('Kontrol',allow,'grok')
                    print('İmzalı istek, harici izin',allow,code,result)
                    if code!=expected: sys.exit('Beklenmeyen durum')
                print('Yerel kontrol geçti. Model çağrılmadı.')
                return
            print('Her mesaj ayrı işlenir. Çıkmak için /çık')
            while True:
                msg=input('Sen > ').strip()
                if msg=='/çık': break
                if not msg: continue
                remote=args.mode=='grok'
                if remote and input('Bu mesajı xAI sunucusuna gönder? Ücret doğabilir. [e/H] ').lower()!='e': continue
                print(*ask(msg,remote,'grok' if remote else 'local'))
        finally: http.shutdown()
try:
    with tempfile.TemporaryDirectory() as folder: run(folder)
except (KeyboardInterrupt,EOFError): pass
except (OSError,ValueError): sys.exit('Bağlantı veya yanıt hatası. Sunucu ve model ayarlarını denetle.')
