# OMEGA yerel kontrol merkezi

Linux üzerinde Python 3.11 veya daha yenisiyle, depo kökünde:

```sh
sh install.sh
sh start.sh --local
```

Aynı cihazın tarayıcısında `http://127.0.0.1:8765/omega-console` adresini açın.
Başka bir terminalden aynı yerel oturumu denetleyin:

```sh
sh status.sh
sh verify.sh
sh stop.sh
```

Başlatma komutu ön planda çalışır ve Ctrl+C ile de durur. Gerekirse `sh start.sh
--local --port 8766` kullanın. Çalışma dizini varsayılan olarak
`$HOME/.local/state/project-omega` dizinidir. Ayrı örnekler için her kabukta
aynı mutlak `OMEGA_RUNTIME_DIR` yolunu ayarlayın. Özel dizin 0700 izinli
olmalıdır. Port paylaşımı, ağ üzerinden erişim ve dış sağlayıcılar yerel
profilden açılmaz.

## Samsung Android ve Termux

ARM64 ve Android API 26+ hedefinde, kaynak dizinini Termux'un özel ev dizinine
çıkarın ve `sh install-termux.sh` çalıştırın. Python zaten kuruluysa profil
paket indirmez. Ardından yukarıdaki başlatma ve doğrulama komutlarını kullanın.
Bu kurulum tarayıcıdaki Türkçe kontrol merkezini çalıştırır. Yerel model
ağırlıkları, Android uygulaması, fiziksel cihaz kabulü ve imza denetimi ayrı
adımlardır. Bu kurulum için fiziksel Samsung cihaz süresi ölçülmedi.

## Aday bileşenleri

- Yerel profil model veya Owner anahtarı yüklemez. Doğrulama, Türkçe arayüzü,
  sağlık yanıtını ve model/Owner isteklerinin güvenli biçimde reddedildiğini
  HTTP üzerinden kontrol eder.
- İmzalı API ve PostgreSQL için [izole veritabanı profiline](omega_core/README.md)
  ve [restore sınamasına](docs/OMEGA_CROSS_CLUSTER_RESTORE.md) bakın.
- `sh start.sh` mevcut sunucu girişidir. Çevrimdışı konsol için
  `--local` seçeneğini kullanın.

## Önceki yerel pakete dönme

Kurulu oturumu `sh stop.sh` ile kapatın. Önceden sakladığınız sürümün
`SHA256SUMS.txt` dosyasının SHA-256 değerini güvenilir teslim kaydından alın.
`sh rollback.sh /tam/yol/eski/PROJECT-OMEGA-FINAL DEĞER` komutu eski paketin
manifestini ve dosya özetlerini doğrular. Yerel konsolu doğrulanan dosyaların
özel bir geçici kopyasından başlatır. Yalnız doğrulama için komutun sonuna
`--verify-only` ekleyin. Ardından
`sh verify.sh` çalıştırın. Bu işlem PostgreSQL ve Android sürümlerini kapsamaz.

Yerel PostgreSQL yedek ve geri yükleme komutları, yalnızca ayrı Compose
profilinde çalışır. Komut ve SHA-256 akışı
[PostgreSQL profil dokümanında](omega_core/README.md) yer alır.

Onaylı yerel görevlerin plan, durum, duraklatma ve denetim çıktıları için
[yerel görev kuyruğu](docs/OMEGA_LOCAL_TASK_QUEUE_TR.md) belgesini kullanın.

Kalıcı eski kayıtlar ve rollerle PostgreSQL geçişini sınamak için
[izole geçiş provasını](docs/OMEGA_PERSISTED_MIGRATION_TR.md) kullanın.
Bu prova Git geçmişi bulunan çalışma ağacında çalışır.

Seçilmiş Markdown, JSON ve metin dosyalarında yerel arama ve satır kaynakları
için [belge dizini komutlarına](backend/README.md) bakın.

PostgreSQL, Qdrant ve yerel çok dilli E5 ile karma arama isteğe bağlı bir
kurulumdur. Kurulum ve doğrulama komutları
[yerel karma arama kılavuzunda](docs/OMEGA_HYBRID_RETRIEVAL_TR.md) yer alır.

Bağlantı durumlarını ve istek sınırlarını
[yerel sağlayıcı kaydı](docs/OMEGA_LOCAL_CONNECTORS_TR.md) açıklar.

V34 kaynağıyla çalışan izinli stdio araç oturumu için
[yerel MCP istemcisi](docs/OMEGA_LOCAL_MCP_TR.md) belgesini kullanın.

Önceden onaylanmış yerel vektörlerle BM25 ve semantik sıralamayı birleştirmek
için [hibrit arama](docs/OMEGA_HYBRID_RETRIEVAL_TR.md) belgesini kullanın.

İsteğe bağlı [PostgreSQL/Qdrant hibrit profil](docs/OMEGA_HYBRID_QDRANT_TR.md) yerel SQLite profilinden ayrıdır.
