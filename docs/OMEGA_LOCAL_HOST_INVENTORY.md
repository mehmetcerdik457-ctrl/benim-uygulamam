# OMEGA-002: Salt okunur çalışma ortamı envanteri

`node local-model/runtime-profile.mjs --host-inventory` JSON çıktısı üretir.
Mevcut CPU ölçüm API'si ve varsayılan CLI çıktısı değişmedi.

- CPU paralelliği ve görünür cgroup v2 kotası ayrı alanlardır. Görünür sınır fiziksel CPU kapasitesi değildir.
- RAM, Node'un bildirdiği süreç kısıtını ayrı gösterir. `NOT_REPORTED`, sınırsız anlamına gelmez.
- Disk yalnızca çalışma dizininin bağlı olduğu dosya sisteminin toplam ve kullanıcıya kullanılabilir alanını verir.
- GPU yalnızca Linux/Android'de görülen DRM kartlarıyla sınırlıdır. VRAM değeri yalnızca okunabilen kartları toplar; `PARTIAL`, bütün GPU'ların ölçülmediğini belirtir. GPU bulunmadığı veya 0 VRAM olduğu varsayılmaz.
- Ağ yalnızca yerel arayüz sayısını ve durumunu bildirir; internet erişimini ölçmez. IP, MAC, arayüz adı, kullanıcı adı ve dizin yolu çıktıya girmez. Aktif ağ isteği veya dış komut yoktur. Çıktı dışarıya kendiliğinden gönderilmez.
- Windows/macOS'ta DRM ve ağ sayımı desteklenmiyor; fiziksel Android denemesi yapılmış sayılmaz.

Bu çıktı yerel mühendislik kanıtıdır; bağımsız üretim kabulü değildir.
