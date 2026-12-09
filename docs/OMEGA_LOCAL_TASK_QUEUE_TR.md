# Yerel görev kuyruğu

OMEGA'nın yerel görev komutu, onaylı genel test verisinin SHA-256 bütünlük
kontrolünü yapar. Durumu ve denetim olayını özel SQLite dosyasında tutar.
Linux'ta veya uyumlu Termux ortamında doğrulanmış teslim paketini açın.
Git çalışma ağacından kullanım için önce `python scripts/omega_v34_runtime_export.py`
komutuyla V34 kaynağını dışa aktarın (Brotli gerekir).

```sh
state="$HOME/.local/state/project-omega/tasks"
printf '%s\n' 'OMEGA genel test verisi' | sh scripts/omega-task.sh --state-dir "$state" submit --idempotency-key demo-1
sh scripts/omega-task.sh --state-dir "$state" list
sh scripts/omega-task.sh --state-dir "$state" inspect GÖREV_KİMLİĞİ
sh scripts/omega-task.sh --state-dir "$state" approve GÖREV_KİMLİĞİ --expected-sha256 İNCELENEN_PLAN_ÖZETİ
sh scripts/omega-task.sh --state-dir "$state" run --max-steps 5 --max-seconds 10
sh scripts/omega-task.sh --state-dir "$state" inspect GÖREV_KİMLİĞİ
```

`inspect` plan özetini, durumu ve yayımlanmış yerel denetim olayını döndürür.
`list --limit 20 --after KİMLİK` sayfalamayı sürdürür. `cancel KİMLİK` bekleyen
bir görevi iptal eder. `pause` çıktığı zaman sonraki çalıştırmalarda da geçerli
olan duraklatma işaretini oluşturur. `resume` işareti kaldırır. Duraklatma ve
zaman bütçesi görevler arasında denetlenir, başlamış bütünlük hesabı biter.

Bu profil işletim sistemindeki kullanıcıya ve 0700 izinli durum dizinine
güvenir. Genel test metni SQLite dosyasına yazılır. Özel belge, parola veya
anahtar vermeyin. Seçilebilir işlem `sha256_text` ile sınırlıdır. Denetim
olayı yerel bir zincir hash'i taşır. İmzalı Android Owner doğrulaması ve
bağımsız kabul, ayrı iş akışlarıdır.

## İki imzalı yerel kuyruk

Eski işletim sistemi kullanıcı onaylı akış değişmedi. Ayrı ve boş bir
durum dizininde imzalı modu önce iki bağımsız Ed25519 **açık** anahtarıyla
etkinleştirin (her dosyada ham 32 bayt anahtarın küçük harfli 64 hex karakteri):

```sh
state="$HOME/.local/state/project-omega/signed-tasks"
sh scripts/omega-task.sh --state-dir "$state" configure-signed \
  --owner-public-hex /yerel/sahip-acik.hex --auditor-public-hex /yerel/denetci-acik.hex
sh scripts/omega-task.sh --state-dir "$state" signed-run --permit /yerel/izin.json
```

İlk komut bu deftere özgü rastgele `audience` değerini verir. `submit` ile
oluşan görev kimliği ve `inspect` çıktısındaki `plan.expected_sha256`, izin
zarfının `task` ve `plan_sha256` alanlarına girer. Zarf, `permit` ve
`signatures` nesnelerinden oluşur. İzin şeması
`omega.local.execution-claim.v1`, amacı `CLAIM_LOCAL_ONLY`; yeni 32 baytlık
nonce küçük harf hex, zamanlar UTC Unix saniyesi, geçerlilik en fazla 120
saniyedir. `omega_runtime/local_execution_claim.py` içindeki `signed_bytes`
sahip ve denetçi için farklı imzalanacak baytları tanımlar; imzalar küçük
harfli 128 hex karakter olarak `owner` ve `auditor` alanlarına yazılır.
Özel anahtarlar bu kuyruğa verilmez.

İmzalı modda eski `approve` ve `run` ile yürütme yapılamaz. Yalnızca
belirtilen görev için yerel `sha256_text` çalışır. Nonce, görev durumu,
denetim zinciri ve inceleme aynı SQLite işleminde tamamlanır; bir yazma
hatasında hiçbiri kalıcı olmaz. Duraklatma yeni çalıştırmayı engeller.
Bu akış mevcut API’ye, harici araçlara veya üretim kabulüne yetki vermez.
Defteri kopyalamak ya da eski bir yedeğe döndürmek tekrar korumasını
korumaz; eski izinler için o kopyayı kullanmayın.
