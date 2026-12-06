# Yerel MCP istemcisi

Doğrulanmış teslim paketinde veya V34 kaynağı dışa aktarılmış Git çalışma
ağacında aşağıdaki komutları çalıştırın.

```sh
sh scripts/omega-mcp.sh list
printf '%s' 'OMEGA genel test dizgisi' | sh scripts/omega-mcp.sh hash
```

İstemci paketteki kaynağın sabitlenmiş özetini doğrular, sabit V34
sunucusunu stdio üzerinden başlatır ve MCP 2025-03-26 başlangıç ile araç
listesi yanıtlarını denetler. İzinli araç `sha256_text`, yalnızca açıkça
verilen ve en çok 4096 bayt olan genel UTF-8 test verisini işler. Satır
sonları dahil tam girdinin denetim özetini döndürür.

İstemci kendi ortam değişkenlerini sunucuya iletmez. Oturum beş saniye
içinde tamamlanır veya sonlandırılır. Sunucu kimliği, araç adı, girdi şeması
ya da yanıt özeti değişirse istek reddedilir. Çıktıda kullanıcı girdisi
bulunmaz. Uzak sunucular, dinamik araç yükleme, modelden otomatik aracı
çağırma ve imzalı Owner onayı bu yerel profilin kullanım kapsamı dışındadır.
