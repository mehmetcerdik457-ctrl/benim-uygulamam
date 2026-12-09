# PR #164 entegrasyon dalı

Kaynak: 46037de9d9889dd62a32120cbe0315cc58a5eaf8; ağaç:
88665b9d08fec81287f9dba38b512b9e1ffcbd3a. 80d19ea: NOT_AVAILABLE.

## Ayrı kapsamlar

- OMEGA-001…100: özgün şartname ve sabit parmak izleri. Uygulama ve test
  incelemesi bağımsız kabulden ayrıdır.
- MASTER: AI_MASTER_ROADMAP.md dosyası ayrı kapsamdır; OMEGA numaralarını
  yeniden kullanmaz ve bu değişiklik bu yol haritasını kabul etmez.
- CONN: docs/OMEGA_LOCAL_CONNECTORS_TR.md ayrı işletim kapsamıdır. Dot
  bağlayıcı erişimi OMEGA'nın runtime erişimi değildir.
- Tarihsel 39 satır ve aday mühendislik matrisi bağımsız kabul yerine geçmez.

## İnceleme ve icra ayrımı

Mevcut iki Ed25519 imzasının biçimi korunur. Yeni `--review-scope` ve
`--review-scope-sha256` seçenekleri, makbuzdan bağımsız edinilmiş kapsamı
zorlar. Kapsam şeması `omega.acceptance.review-scope.v1`; sahibi ve
denetçinin ham Ed25519 açık anahtarlarının SHA-256 özeti ayrı ayrı
`owner_key_sha256` ve `auditor_key_sha256` alanlarındadır. `requirements`
nesnesi madde başına `source_commit`, `run_id`, `test_log_sha256`,
`device` ve `reviewer` değerlerini sabitler. Denetim bu kapsamla tekrar
çalıştırılabilir ve hiçbir yürütme izni veya üretim kabulü vermez.

SQLite yerel icra kabulü, ayrı `omega.local.execution-claim.v1` sözleşmesidir.
Bu bileşen bir görevi çalıştırmaz, mevcut API rotalarına bağlı değildir ve
üretimde devreye alınmamıştır. Güvenilir yerel kayıt, daha önce incelenmiş
plan özetini sabitler; iki ayrı imza kısa süreli izin, hedef defter, plan,
görev ve nonce'a bağlanır. Tek SQLite işlemi nonce yazımı ile PENDING →
CLAIMED geçişini birlikte tamamlar. Sonrasında çökme olursa otomatik tekrar
yapılmaz. İnceleme makbuzu yürütme izni değildir. Defter sahibi tarafından
korunan, kalıcı ve tek bir yerel dosya olarak kullanılmalı; yeniden
oluşturma, geri sarma veya birden fazla kopya replay korumasını bozar.

## Kabul kapıları

1. Fiziksel Samsung, Owner, yeniden başlatma ve cihaz/Play sertifikaları yok.
2. İzole yerel PostgreSQL kanıtı mevcut; yetkili boş Neon hedefi ve canlı geri yükleme yok.
3. Yerel köken/bütünlük kanıtı mevcut; eşleşen platform yayını ve rollback yok.
4. Test imzaları mevcut; bağımsız denetçi ve gerçek sahip imzaları yok.

Main, üretim, imzalama anahtarları ve ödeme kaynakları bu dalın kapsamı değildir.
