# Committed Python source index (candidate)

Run only on an authorized trusted local Git checkout with a complete object database. Example: `python scripts/omega_source_index.py --repo . --commit <40-character-commit-sha>`. Add `--previous <40-character-commit-sha>` to produce a delta. The report contains only changed Python files, deleted path IDs, and counts. Use a full snapshot first and apply each delta to a separately protected index. Untracked files, worktree edits, symlinks, submodules and non-Python files are excluded. No source is imported or executed. SHA-256 covers actual Git blob bytes; AST relationships expose hashed identifiers, lexical parents and lines, not resolved dynamic calls. Hashes are not anonymization: keep output local and access-controlled. Local Git repository configuration and object store must be trusted; no automatic fetch is permitted. The command has bounded file, byte, node, relationship and elapsed-time budgets, and returns a fixed error without partial report on invalid input. This is not a live watcher, webhook, cross-language index, encrypted store or full independent requirement acceptance. The tests use disposable committed Git fixtures; no user files outside scope are inspected.

Source: OMEGA PR #128, commit `7cd9e10c03238187eb9c7b4cd7dc10fca103fe2b`; carried onto the tested #141 candidate without promoting the old evidence map. Production acceptance remains separate.

## OMEGA-015: dosya türü sınıflandırması

```sh
python3 scripts/omega_source_index.py --repo /yetkili/checkout --commit TAM_COMMIT_SHA --classify
```

Bu mod Python, JavaScript, TypeScript, C++, Shell ve yapılandırma
dosyalarını ad/uzantı üzerinden sınıflandırır. Genel JSON, yapılandırma
olduğu bilinmiyorsa ayrı kategoridir; .h tek başına C/C++ ayrımı yaptırmaz.
Uzantısız ve bilinmeyen dosyalar UNKNOWN olarak kalır. Dosya gövdeleri,
çalışma ağacındaki değişiklikler, sembolik bağlantılar ve alt modüller
okunmaz. Rapor ham yol yerine yol özetini içerir; bu özet anonimleştirme
değildir. Uzantı güven kanıtı değildir ve herhangi bir içerik okuma veya
çalıştırma yetkisi vermez.

İsteğe bağlı --previous TAM_COMMIT_SHA, eklenen, değişen, değişmeyen ve
silinen yolları iki commit arasında karşılaştırır. İçerik okunmadan Git
nesne kimliği karşılaştırılır. Varsayılan Python AST indeksleme modu
değişmez. Üretim kabulü ve çalışma alanı/disk envanteri ayrı kalır.
