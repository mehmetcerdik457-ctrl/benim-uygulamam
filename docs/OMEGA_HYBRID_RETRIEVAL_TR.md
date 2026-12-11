# Yerel hibrit arama

OMEGA, açıkça onaylanan kaynak satırlarını BM25 ve kosinüs benzerliği ile
sıralar. İki sırayı Reciprocal Rank Fusion ile birleştirir. Her iki sıranın
kapsamı, aynı SQLite okuma anında erişim, saklama süresi, kaynak sürümü ve
satır özeti doğrulanan satırlardır.

Onaylanan kapsamı `omega.hybrid-scope.v1` biçiminde kaydedin. Örnekteki
değerleri onayladığınız gerçek özetler ve kaynaklarla doldurun.

```json
{
  "schema": "omega.hybrid-scope.v1",
  "owner_id": "operatörün 64 karakterlik sahibi",
  "clearance": "public",
  "query_sha256": "sorgunun tam UTF-8 metin özeti",
  "vector_bundle_sha256": "vektör dosyasının SHA-256 özeti",
  "documents": [
    {
      "id": "fixture-tr-01",
      "path": "rehber.txt",
      "line": 1,
      "revision": "içe aktarma sırasında dönen kaynak özeti",
      "text_sha256": "satır metninin UTF-8 SHA-256 özeti"
    }
  ]
}
```

Onaylanan `omega.vector-bundle.v1` dosyası aynı kimlikleri taşır. Model
kimliği, 40 karakterlik model revizyonu, boyut ve `l2` normalizasyonu
`model` alanındadır. `documents` dizisi `id` ve `vector` alanlarına,
`query` nesnesi `vector` alanına sahiptir. Sorgu ve belge vektörlerini
aynı sabit model revizyonuyla üretin. Yerel operatör, onayından önce
vektörlerin bu metinlerden üretildiğini doğrular.

```sh
python -m backend.hybrid_retrieval --db /özel/omega/index.sqlite \
  --owner-id "$OMEGA_LOCAL_OWNER" --clearance public \
  --scope ./approved-scope.json --scope-sha256 "$APPROVED_SCOPE_SHA256" \
  --vectors ./vectors.json 'kurulum rehberi'
```

İstemci yerel dosyaları okur. Sorgu metni, kapsam dosyası ve vektör paketi
özetleri eşleşmelidir. En fazla 256 satır ve 2048 boyut kabul edilir.
Sonuçta kaynak bilgisi, kanal sıraları ve kosinüs benzerliği bulunur.
Kaynak metni güvenilmeyen içerik olarak işaretlenir. Kaynak unutulursa,
süresi dolarsa veya yeni sürümle değiştirilirse önceki vektör satırı
sonuçlardan çıkar. Vektör dosyaları operatörün kendi saklama politikasına
tabidir. Yerel temel BM25 komutu `python -m backend.retrieval` ile açılır.

Sabitlenmiş ve yerel CPU'da ölçülmüş MiniLM ile vektör oluşturmak için
[model kurulumunu](../local-model/README.md) kullanın. Arşivdeki sentetik
değerlendirme paketi, farklı dillerdeki kaynak ve sorgu eşleşmelerini
yeniden incelemek için kullanılabilir.

PostgreSQL/Qdrant/E5 opt-in profili ayrı çalışır: [Qdrant profili](OMEGA_HYBRID_QDRANT_TR.md).
