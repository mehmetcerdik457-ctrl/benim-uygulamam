# MEHMET AI Backend P1

Server-side bridge for the existing PWA contract.

## Endpoints
- GET /api/health
- GET /api/providers
- GET /api/models (retired: 410; no upstream call)
- GET /api/vault/status
- GET /api/owner/status
- POST /api/chat (retired: 410; no upstream call)
- POST /api/v1/owner/chat (dual P-256 signatures, replay protection, explicit `allow_external: true` for remote calls)
- POST /api/research (fail-closed until P3)

## Secrets
OPENAI_API_KEY must exist only in the deployment environment. Never commit it.

## Default model
OPENAI_MODEL defaults to gpt-5.6-luna. Allowed models are controlled with OPENAI_ALLOWED_MODELS.

## Security posture
- request body and message caps
- in-memory rate limiting
- provider allowlist
- provider errors do not leak response bodies
- no API key in browser/PWA
- hosted profile exposes only liveness and the signed Owner route; legacy unsigned routes must not be used
- rollback to an older unsigned provider route is not permitted

## Yerel belge arama

`python -m backend.retrieval` seçilmiş Markdown, JSON ve TXT belgelerini SQLite içinde çevrimdışı arar. Kaynak seçimi için göreli dosya yolu ve daha önce onaylanmış SHA-256 gerekir. Her sonuç yerel kaynak yolunu, satır numarasını, içerik sürümünü ve doğrulama zamanını içerir.

```sh
retrieval_dir=$(mktemp -d)
owner_id=$(printf '%s' 'local-operator' | sha256sum | cut -d' ' -f1)
doc_sha256=$(sha256sum README.md | cut -d' ' -f1)
python -m backend.retrieval --db "$retrieval_dir/index.sqlite" --owner-id "$owner_id" --clearance public \
  ingest --root . --path README.md --sha256 "$doc_sha256" --access-level public
python -m backend.retrieval --db "$retrieval_dir/index.sqlite" --owner-id "$owner_id" --clearance public \
  search 'OMEGA'
python -m backend.retrieval --db "$retrieval_dir/index.sqlite" --owner-id "$owner_id" --clearance public \
  forget README.md
```

Dosya onayı ve gizlilik sınıflandırması yerel işleticiye aittir. `--owner-id` ve `--clearance` işleticiye ait kapsam etiketleridir. SQLite dizini işletim sistemi hesabının erişimiyle korunur. Yalnızca yerel dizinde tutulması onaylanmış, hassas olmayan `public` ve `internal` belgeler kullanılabilir. Tanınan sır biçimlerini içeren belgeler geri çevrilir. Dizin ve içeriği Git'e eklemeyin.

Arama, bütün terimleri içeren satırları BM25 ile sıralar. Terim ve satır uzunluğu istatistikleri, arayan işleticiye açık ve saklama süresi dolmamış satırlardan hesaplanır. Eşit skorda kaynak yolu ve satır numarası kullanılır. Dönen satırlar güvenilmeyen içerik olarak işaretlenir.

Yeni dosya özeti aynı yolun önceki dizin kaydını değiştirir. Varsayılan 30 günlük saklama süresi sona erince kayıt aramada görünmez. `forget` kaynak dosyasını koruyarak dizindeki satırları, terimleri ve provenance kaydını kaldırır. Etkin SQLite dizini dışında kalan kopyalar ayrıca yönetilir.

### Sohbet dışa aktarımı

Onaylı ve hassas bilgi içermeyen bir sohbeti UTF-8 `.jsonl` dosyasıyla aktarabilirsiniz. İlk satır biçim sürümünü, sonraki her satır bir iletiyi içerir. İleti rolü `user`, `assistant` veya `system` olabilir. Zamanı UTC olarak yazın. Bu şema sağlayıcıların özel dışa aktarım biçimlerinden bağımsızdır.

```jsonl
{"schema":"omega.chat-export.v1"}
{"role":"user","timestamp":"2026-11-28T16:52:00Z","text":"Çevrimdışı kurulum nasıl çalışır?"}
```

Yukarıdaki `ingest` komutunda sohbet dosyasını ve onaylanmış SHA-256 özetini verip `--format chat-jsonl` ekleyin. Arama ileti metnini sıralar ve özgün dosya satırıyla birlikte rolü ve zamanı döndürür. Geçersiz veya tanınan sır biçimi içeren tek ileti, aktarımın tamamını geri çevirir.

### Yerel PDF metni

Metin katmanı bulunan onaylı bir `.pdf` dosyasını aktarırken `ingest` komutuna `--format pdf` ekleyin. Kaynak dosyanın SHA-256 özeti ayrıştırmadan önce doğrulanır. Sonuç, çıkarılan metin katmanındaki sayfa ve satır numarasını taşır.

Bu seçenek Linux sistemindeki `/usr/bin/pdftotext` (Poppler), `bubblewrap` ve `prlimit` araçlarını kullanır. İzole işlem dosyayı standart girdiden alır. Ağ arayüzleri, çalışma alanı ve kullanıcı dizini işlemden yalıtılır. Yalıtım başlatılamazsa aktarım durur. İşlem 128 KiB giriş, 32 sayfa, 128 KiB çıktı, 384 MiB adres alanı, 3 saniye CPU süresi ve 8 saniye toplam süre sınırlarına tabidir. Çıktıdaki tanınan sır biçimleri aktarımı durdurur. Taranmış görüntülerin metne çevrilmesi için ayrı OCR gerekir.

Yerel doğrulama Debian 13 üzerinde sistem paketleri `poppler-utils 25.03.0-5+deb13u4`, `bubblewrap 0.12.0-1~deb13u1` ve `util-linux 2.41.5-0+deb13u1` ile yapıldı.
