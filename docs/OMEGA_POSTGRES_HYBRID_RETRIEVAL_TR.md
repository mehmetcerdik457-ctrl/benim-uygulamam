# Yerel hibrit belge araması

Hibrit arama ayrı bir Python komutudur. PostgreSQL kaynak yolunu, belge SHA-256 özetini, satırları ve erişim sınıfını saklar. Qdrant vektör ve rastgele satır kimliklerini saklar. BM25 ve çok dilli E5 sıralamaları birleştirilir. Her sonuç PostgreSQL'de seçili sahibin geçerli erişimiyle tekrar eşleştirilir. Sonuçlar alıntı ve indekslendiği sürümün SHA-256 özetini içerir.

`requirements-hybrid.txt` bağımlılıklarını bir Python sanal ortamına kurun. Python 3.12 ve Linux x86-64 üzerinde doğrulanmıştır. Modelin ONNX dosyasını ve tokenizer dosyasını aşağıdaki sabit model revizyonundan bir yerel dizine alın. Uygulama dosya adını, boyutu ve SHA-256 özetini doğrular. Model çalışırken dosya indirmez.

- Revizyon `614241f622f53c4eeff9890bdc4f31cfecc418b3`, kaynak [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small/tree/614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx).
- `model_qint8_avx512_vnni.onnx`, 118.346.824 bayt, özet `dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88`.
- `tokenizer.json`, 17.082.730 bayt, özet `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39`.

Yerel PostgreSQL ve Qdrant uçlarını yalnızca loopback'e bağlayın. PostgreSQL'de özel bir veritabanı ve önceden oluşturulmuş `LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS` çalışma rolü kullanın. Bu rolün rol üyeliği bulunmamalıdır. Ayrı yönetici ve çalışma rolü JSON dosyalarına `host`, `port`, `dbname`, `user` ve `password` yazın. Her iki dosyayı da yalnız sahibinin okuyabileceği şekilde koruyun. Komut `host` için sayısal loopback ve `port` için tamsayı bekler. `PGSERVICE` boş olmalıdır.

```sh
python -m backend.postgres_hybrid_retrieval --pg-config /tam/yol/admin.json migrate --runtime-role omega_search_app
python -m backend.postgres_hybrid_retrieval --pg-config /tam/yol/runtime.json ingest \
  --owner-id "$OMEGA_DOCUMENT_OWNER_ID" --clearance internal --qdrant-port 6333 \
  --model-directory /tam/yol/e5 --root /tam/yol/onaylı-belgeler \
  --path örnek.txt --sha256 "$OMEGA_APPROVED_SOURCE_SHA256" --access-level internal
python -m backend.postgres_hybrid_retrieval --pg-config /tam/yol/runtime.json search \
  --owner-id "$OMEGA_DOCUMENT_OWNER_ID" --clearance internal --qdrant-port 6333 \
  --model-directory /tam/yol/e5 'veritabanı erişim sınırları'
python -m backend.postgres_hybrid_retrieval --pg-config /tam/yol/runtime.json forget \
  --owner-id "$OMEGA_DOCUMENT_OWNER_ID" --clearance internal --qdrant-port 6333 \
  --model-directory /tam/yol/e5 örnek.txt
```

Sahip kimliği mevcut yerel profille aynı 64 karakterli küçük harfli onaltılık biçimi kullanır. Çağıran yerel operatör kimlik ve sınıflandırmayı belirler. PostgreSQL bağlantı parolası güvenilir OMEGA istemcisinde kalmalıdır. Bu parola doğrudan verilen bir taraf, aynı çalışma rolünde farklı uygulama oturumu kapsamı seçebilir. Aynı makinedeki diğer güvenilmeyen süreçlerden de PostgreSQL ve Qdrant saklama dizinlerini ve erişim uçlarını izole edin.

İndeks açıkça seçilen metin, Markdown ve JSON ile çalışır. Dosya özetini onaylı kayıttan sağlayın. Sembolik bağlantılar ve sabit bağlantılar reddedilir. Her dosyada en çok 64 boş olmayan satır, sahip başına 2.048 satır ve varsayılan 30 günlük erişim süresi vardır. İndekslenmiş veriyi dosya değiştiğinde yeni onaylı SHA-256 ile yeniden alın. Süresi dolmuş alıntılar gösterilmez. Süresi dolan dosyaları kalıcı dizinden silmek için unutma komutu gerekir.

Yeni revizyonun Qdrant yazımı başarısız olursa o revizyon aramaya açılmaz. Aynı onaylı belgeyi tekrar indekslemek bekleyen revizyonu değiştirir. Unutma PostgreSQL kaydını kaldırır ve vektör silme isteğini kalıcı kuyruğa alır. `vector_cleanup_pending` sonucu fiziksel vektör temizliğinin beklediğini gösterir. Qdrant düzeldiğinde aynı unutma komutunu tekrar çalıştırmak kuyruğu ilerletir.

Mevcut SQLite tabanlı belge dizini ve yerel web konsolu kendi giriş noktalarıyla çalışmaya devam eder. Hibrit doğrulama ayrı geçici PostgreSQL 16.16 ve Qdrant 1.15.5 ile gerçek E5 CPU çıkarımı üzerinde yürütülür.

Aynı doğrulama için önce smoke betiğindeki iki sabit imajı yerel Docker
imaj deposuna indirin. Sanal ortama `pytest` kurup depo kökünde
`python scripts/omega_hybrid_smoke.py --model-directory /tam/yol/e5` çalıştırın.
Betik geçici parolalarla iki loopback servisi açar, testleri yürütür ve
oluşturduğu konteynerleri kaldırır.
