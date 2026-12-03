# Yerel Qwen aday değerlendirmesi

Komutları `local-model/` dizininde çalıştırın. Gereken Node bağımlılıklarını `npm install --ignore-scripts --no-audit --no-fund` ile kurun. Daha önce doğrulanmış bir kopyadan değerlendirme yapmak için model dosyalarının bulunduğu dizini belirtin. Dizinde `config.json` ve `onnx/model_q4.onnx` dahil `candidate-assets.mjs` dosyasında listelenen tüm varlıklar bulunmalıdır.

```sh
OMEGA_CANDIDATE_ASSET_DIR=/path/to/model-files node candidate-proof.mjs
```

Değerlendirme her dosyanın boyutunu ve sabitlenmiş özeti doğrulayıp geçici dizine kopyalar. Herhangi bir dosya eksikse veya doğrulanamazsa durur. Bu mod ağdan model yüklemeye çalışmaz ve yaklaşık 798 MB geçici alan kullanır. İlk indirmeye açıkça izin vermek için `OMEGA_CANDIDATE_DOWNLOAD=1 node candidate-proof.mjs` komutunu kullanın.

Değerlendirme tamamlandığında sonuçları `candidate-evidence/qwen.json` dosyasından okuyun ve `cd candidate-evidence && sha256sum -c SHA256SUMS.txt` ile doğrulayın.
