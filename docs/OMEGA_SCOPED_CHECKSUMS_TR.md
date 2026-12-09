# OMEGA-019: Kapsamı sınırlı Git checksum dizini

Bu komut yalnızca yerel, güvenilen bir Git kopyasında ve açıkça belirtilen normal
Git dosyalarında çalışır. Dal adı değil, tam commit SHA kullanır. Varsayılan mod
dosyanın içeriğini okumaz; yol özeti, Git blob kimliği, Git modu ve bayt boyutundan
kanonik SHA-256 üretir. Git'in tuttuğu mod, tarih veya fiziksel dosya izinleri değildir.

```sh
python scripts/omega_source_index.py --checksums --repo . \
  --commit "$(git rev-parse HEAD)" --previous "$(git rev-parse HEAD^)" \
  --include-path README.md --include-path scope.yaml
```

Yalnızca içeriği açıkça izinli dosyalar için `--hash-content` ekleyin. Bu mod
çalışma dizinini değil, güncel commit'teki blob baytlarını okur; içeriği çıktıya
yazmaz. Eski sürüm yalnızca metaveri karşılaştırması için kullanılır. Şema, commit
kimlikleri, değişiklik durumu ve `index_sha256` çıktıyı tekrar üretilebilir kılar.
`index_sha256`, kendi alanı hariç rapor nesnesinin Python JSON sıralı anahtarlar,
ASCII kaçışı ve boşluksuz ayraçlarla kodlanmış SHA-256 değeridir.

Sembolik linkler ve alt modüller izlenmez; eksik kapsam veya sınır aşımı kısmi
başarı üretmez. Dosya başına 256 KiB, toplam 4 MiB içerik sınırı ve 15 saniyelik
Git okuma bütçesi vardır. Hash'ler anonimleştirme veya imza değildir: düşük
entropili gizli içerikleri hash'lemek ya da bu dizini herkese açık paylaşmak
uygun değildir. Bu yerel kanıt üretim kabulü veya Drive/disk kapsamı değildir.

## Yerel provenance kaydı (OMEGA-020)

Yetkili yerel çağıran, `scripts.omega_git_provenance.record_git_snapshot` ile
dizini mevcut SQLite `MetadataStore` tablosuna bağlayabilir. Checkout ve dosya
kapsamını çağıran yetkilendirir; bu işlev HTTP uç noktası değildir ve OAuth izni
vermez. Depo ve sahip için ham hesap bilgisi değil, ayrı 64 karakterli opak
kimlikler kullanılır. SHA ve dosya özeti aynı kaynağı tekrar tanımlamaya yarar;
sahip, depo veya commit değişirse kaynak kimliği değişir.

Bir dosya reddedilirse bütün toplu yazma geri alınır. İçerik özeti yalnızca
`hash_content=True` ile sabitlenir ve sahip, izin düzeyi ve saklama süresi
kontrolleri geçilirse okunabilir. Kayıt zamanı güvenilen saatten gelir. Süresi
dolan kayıtların görünmemesi fiziksel silme, üretim kabulü veya dış erişim
kanıtı değildir.

SQLite artık kaynak kimliğiyle birlikte opak depo kimliğini, tam commit SHA'sını,
yolun SHA-256 özetini ve dosya metaverisinin SHA-256 özetini saklar. Bunlar
veritabanı yeniden açıldıktan sonra da aynı sahip ve saklama kontrolleriyle
okunur; ham dosya yolu kaydedilmez. Eski kaynak kayıtları kendiliğinden
değiştirilmez. Bir Git kaydı tekrar alınırsa aynı sürüm bağı korunur; çelişki
toplu işlemi geri alır. Özetler veritabanına doğrudan yazabilen bir tarafa karşı
imzalı veya bağımsız kabul kanıtı değildir.
