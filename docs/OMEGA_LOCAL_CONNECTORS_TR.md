# Yerel sağlayıcı kaydı

Yerel kontrol merkezindeki **Bağlantılar** bölümü, çalışmakta olan sunucunun
sağlayıcı kaydını gösterir. Aynı makinede `GET /api/local/connectors` ile kayıt
JSON olarak okunabilir. Bu uç nokta doğrudan IPv4 loopback ve yerel Host başlığı
gerektirir. Yerel rotaları ters vekil üzerinden yayımlamayın.

Kayıt, yapılandırma durumunu son gerçek istek sonucundan ayrı gösterir.
Sayfa veya JSON okunurken sağlayıcıya istek gönderilmez. Beş dakika sonra
sonuç zaman aşımına uğrar. Kimlik bilgisi veya model yapılandırması
değişirse yeni bir çağrı gözlenene kadar durum `UNTESTED` olur. Her süreç
kendi gözlemlerini tutar. Kayıtta kimlik bilgisi değişkeninin adı bulunur.
Değerler, model yapılandırma dizgileri, sorgular ve yanıt gövdeleri kayda girmez.

Her sağlayıcı aynı anda iki istek kabul eder. Bir sonraki istek `429
PROVIDER_BUSY` alır. Bu durumda ve sağlayıcı hatasında aynı istem tekrarlanmaz
ve başka bir sağlayıcıya aktarılmaz. `auto` mevcut yerel rotayı önceliklendirir.
Önceden izin verilmiş dış sağlayıcı seçimi geçerli imzalı onayla yapılır.
Mevcut OpenAI ve Owner istemci sözleşmeleri kendi girişlerini kullanmaya devam
eder. Doğrulama için çevrimdışı yerel profili `sh verify.sh` ile sınayın.
