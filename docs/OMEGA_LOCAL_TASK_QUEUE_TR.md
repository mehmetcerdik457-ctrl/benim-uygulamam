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
