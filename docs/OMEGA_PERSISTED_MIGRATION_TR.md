# OMEGA schema4 geçiş provası

Prova, `4ee47fcf566cd594ade2c33996637b55482a68d8` commit’indeki nonce
öncesi şemayı kurar ve `70897dc24cb1e747d6d5dcfc71f6b622a8ddd2ef`
commit’indeki `002_request_nonces.sql` geçişini uygular. `001_init_omega.sql`
dosyasının iki commit’te bayt düzeyinde eşleştiğini denetler.

Yerel Docker'da sabit özetli PostgreSQL imajlarını kullanır. İmaj yoksa Docker Hub'dan bu özete göre çeker.
Her koşu ağ bağlantısı kapalı iki geçici küme oluşturur ve sonunda kaldırır.
Çalıştırma için Git geçmişine ve yerel Docker Unix soketine erişim gerekir.

```bash
./omega_core/ci_persisted_migration.sh . HEAD 16
./omega_core/ci_persisted_migration.sh . HEAD 18
```

1. Sentetik aktif ve silinmiş kayıtlar ile mevcut okuyucu ve yazıcı rol
   üyelikleri oluşturulur. Geçiş öncesi yedek özeti kaydedilir.
2. Geçişte kontrollü hata tetiklenir. Şema eklemesinin geri alındığı ve mevcut
   kayıtlarla yetkilerin korunduğu doğrulanır.
3. Gerçek geçiş uygulanır. Mevcut kayıtlar ve rol üyelikleri karşılaştırılır.
   Yetkili role nonce yazma ve okuma, yetkisiz role erişim engeli ve tekrarlanan
   nonce reddi doğrulanır. Geçişi ikinci kez uygulama isteği reddedilir.
4. Geçiş öncesi yedek ayrı boş kümeye tek işlemde yüklenir. Başlangıç
   kayıtları ve etkin yetkiler bire bir karşılaştırılır. Rol üyelikleri
   hedefte açıkça yeniden kurulur.

Bu prova PostgreSQL 16 ve 18'de kendi ana sürümleri içinde çalışır. Ayrı kümeye
geri yükleme, geçiş öncesi anlık görüntüyü doğrular. Üretim eşdeğeri veri,
sürüm düşürme sırasında geçiş sonrası yazıların taşınması, RTO/RPO,
barındırılan staging rollback ve bağımsız kabul ayrı kanıt gerektirir.
