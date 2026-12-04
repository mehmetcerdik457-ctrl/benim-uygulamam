# Yerel Qwen aday değerlendirmesi

## SmolLM2 CPU ve tarayıcı doğrulaması

Komutları `local-model/` dizininde çalıştırın. İlk kurulum için `npm ci --ignore-scripts --no-audit --no-fund` çalıştırın. İlk model indirmesini `OMEGA_SMOLLM_DOWNLOAD=1 node build.mjs` ile başlatın. Sonraki çalıştırmalarda `node build.mjs` mevcut dosyaları sabit boyut ve SHA-256 değerleriyle doğrular.

`node proof.mjs` aynı doğrulanmış dosyalarla CPU çıkarımını, iki aşamalı seçenekli planlama görevini ve Türkçe/İngilizce örnekleri çalıştırır. `npx playwright install chromium` sonrasında `node locale-proof.mjs` ve `node browser-proof.mjs` ile tarayıcı doğrulamasını çalıştırın. `evidence/` altındaki CPU ve tarayıcı raporlarının SHA-256 değerleri ayrı ayrı doğrulanabilir.

## Qwen aday modeli

Komutları `local-model/` dizininde çalıştırın. Gereken Node bağımlılıklarını `npm install --ignore-scripts --no-audit --no-fund` ile kurun. Daha önce doğrulanmış bir kopyadan değerlendirme yapmak için model dosyalarının bulunduğu dizini belirtin. Dizinde `config.json` ve `onnx/model_q4.onnx` dahil `candidate-assets.mjs` dosyasında listelenen tüm varlıklar bulunmalıdır.

```sh
OMEGA_CANDIDATE_ASSET_DIR=/path/to/model-files node candidate-proof.mjs
```

Değerlendirme her dosyanın boyutunu ve sabitlenmiş özeti doğrulayıp geçici dizine kopyalar. Herhangi bir dosya eksikse veya doğrulanamazsa durur. Bu mod ağdan model yüklemeye çalışmaz ve yaklaşık 798 MB geçici alan kullanır. İlk indirmeye açıkça izin vermek için `OMEGA_CANDIDATE_DOWNLOAD=1 node candidate-proof.mjs` komutunu kullanın.

Değerlendirme tamamlandığında sonuçları `candidate-evidence/qwen.json` dosyasından okuyun ve `cd candidate-evidence && sha256sum -c SHA256SUMS.txt` ile doğrulayın.

## Yerel CPU ve bellek ölçümleri

`node runtime-profile.mjs` komutu, model ağırlıkları veya ağ bağlantısı olmadan bu makinenin Node, mimari, erişilebilir işlemci paralelliği ve RAM bilgilerini JSON olarak yazar. `visibleCgroupV2CpuQuotaCores`, görülebilen en dar cgroup v2 CPU kotasıdır. Sonlu bir kota okunamadığında değer `null` olur. Bellek kapasitesi, Node tarafından bildirilen işlem sınırı ile makine toplamının küçük olanıdır.

Qwen ve SmolLM2 CPU değerlendirmeleri donanım profilini ve her stratejinin duvar saati ile işlem CPU süresini kanıta ekler. `processLifetimePeakRssKiB`, süreç başladığından beri gözlenen en yüksek kullanım değeridir. GPU yürütme, kullanılabilir VRAM ve hedef telefon performansı için o donanımda ayrı ölçüm gerekir.
