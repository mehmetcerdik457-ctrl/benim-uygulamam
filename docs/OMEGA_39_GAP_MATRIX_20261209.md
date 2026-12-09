# OMEGA HEDEF MADDELER — KAYNAK VE GÜVENLİK BOŞLUK MATRİSİ

Kaynak: PR #164 head `46037de9d9889dd62a32120cbe0315cc58a5eaf8` (açık, `draft: true`, birleştirilmemiş).
Şartname metinleri: `docs/OMEGA_100_STEPS.md` — **100 madde, tamamı `[ ] YAPILACAK`**.

Bu tablo, emrin 6. maddesinde özellikle sayılan maddeleri listeler. Sınıflandırma
`OMEGA_HISTORICAL_EVIDENCE_AUDIT_2026-11-28.md` kurallarına göre yapılır ve **yalnızca
kaynak varlığını** gösterir — kabul kanıtı değildir.

| Madde | Şartname metni | PR #164'te gözlenen kaynak | Test koştu mu | Sınıf |
|---|---|---|---|---|
| OMEGA-033 | Ağ erişimi varsayılan kapalı yerel model adapter'ı geliştir | local-model/runtime-profile.mjs, local-model/embedding.mjs | HAYIR | PARTIAL |
| OMEGA-038 | Vision rotasını yalnızca açıkça yetkilendirilmiş girdilerde aç | ağaçta vision rotası bulunamadı | HAYIR | NOT_FOUND |
| OMEGA-040 | Model seçimi ve routing kararını secret içermeyen logla | backend/provider_registry.py | HAYIR | PARTIAL |
| OMEGA-055 | Yüksek riskli eylemlerde biyometri veya cihaz kimliği iste | ağaçta Android bridge yok | HAYIR | NOT_FOUND |
| OMEGA-058 | Key revoke, cihaz değişimi ve recovery prosedürü geliştir | scripts/omega_signed_deployment_receipt.py; attestation/README.md key recovery = MISSING | HAYIR | NOT_FOUND |
| OMEGA-059 | Owner state'i at-rest şifrele ve backup sınırlarını tanımla | attestation/README.md owner imzası = MISSING | HAYIR | NOT_FOUND |
| OMEGA-066 | Her eylem sonrası cihaz postcondition doğrulaması yap | ağaçta cihaz postcondition kodu yok | HAYIR | NOT_FOUND |
| OMEGA-070 | Gerçek cihazda kritik akışların kabul testini çalıştır | attestation/README.md device smoke = MISSING | HAYIR | NOT_FOUND |
| OMEGA-085 | Dependency vulnerability review ve pinned update süreci kur | local-model/package-lock.json, requirements-hybrid.txt (pinned) | HAYIR | PARTIAL |
| OMEGA-087 | GitHub Actions kullanımlarını mümkün olduğunca immutable SHA'ya sabitle | .github/workflows/ altında 22 workflow dosyası, SHA pinli | HAYIR | PARTIAL |
| OMEGA-089 | Lint, unit, integration ve privacy/secret check CI kapıları kur | ci.yml, privacy-guard.yml, backend-tests.yml | HAYIR | PARTIAL |

## Ölçülen engeller

- Sandbox'ta `pytest`, `git`, `bwrap`, Docker ve ağ yok; `npm install` çevrimdışı başarısız.
- `OMEGA-070` gerçek fiziksel cihaz gerektirir; hiçbir yazılım ortamında yapılamaz.
- `OMEGA-038`, `055`, `058`, `059`, `066` için kaynak PR #164 ağacında bulunamadı.
- Hiçbir madde `MAIN_VERIFIED` değil; main dalına yazma yapılmadı.

## Kabul sayısı

Kabul edilmiş madde: **0/100**. Üretim kabulü: **YOK**.

`scripts/omega_acceptance_gate.py` kendi docstring'inde sınırı koyar: yerel SHA256 log
bütünlüğünü doğrular, testin dürüstçe koştuğunu değil. `CATALOG_SHA256` sabiti
`d5a3a415efbfbf12eefd862f30d59ca33755add2f1a2859c76fc03b3c49824fc` ile politika
belgesindeki canonical pin aynıdır; parmak izi kataloğu kodda checksum'a bağlanmıştır.

## Çalıştırılan testler (bu denetimde)

- `scripts/kral_omega_receipt.py` sözleşme seti: 9 çalıştı / 9 PASS / 0 skip / 0 fail.
- `local-model/bilingual-quality-split.mjs` ayırımlı puanlama patch'i: 5 çalıştı / 5 PASS.

## Değişmez kayıtlar

- `80d19ea`: **NOT_AVAILABLE**; yerine başka commit kullanılmadı.
- Main dalına yazma ve PR #164 birleştirme: **yapılmadı**.
