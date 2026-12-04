#!/usr/bin/env bash
set -euo pipefail
umask 077

usage="Kullanım: $0 <güvenilir-arşiv.dump> <yeni omega_restore_* veritabanı> <beklenen-sha256>"
if [[ $# -eq 1 && ( "$1" == --help || "$1" == -h ) ]]; then
    printf '%s\n' "$usage"
    exit 0
fi

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
source "$root/scripts/local-postgres.sh"
[[ $# -eq 3 ]] || omega_fail "$usage"
archive="$1"
target="$2"
digest="${3,,}"
[[ "$target" =~ ^omega_restore_[a-z0-9_]{1,45}$ ]] || omega_fail "Geçersiz hedef. Yeni bir omega_restore_* adı kullanın."
[[ "$digest" =~ ^[a-f0-9]{64}$ ]] || omega_fail "Yedekleme sırasında kaydedilen 64 haneli SHA-256 değeri gerekli."
[[ -f "$archive" && ! -L "$archive" ]] || omega_fail "Normal bir arşiv dosyası gerekli."

work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
data="$work/archive.dump"
cat -- "$archive" > "$data"
actual="$(sha256sum < "$data")"
[[ "${actual%% *}" == "$digest" ]] || omega_fail "Arşivin SHA-256 değeri beklenen kayıtla eşleşmiyor."
omega_connect_local "$root"
omega_validate_dump "$data"
omega_db_exec createdb --no-password --host=/var/run/postgresql --port=5432 \
    --username=omega_bootstrap --maintenance-db=postgres --template=template0 "$target" \
    || omega_fail "Yeni veritabanı oluşturulamadı: $target"
omega_psql postgres -qc "REVOKE CONNECT ON DATABASE \"$target\" FROM PUBLIC"

omega_db_exec pg_restore --no-password --host=/var/run/postgresql --port=5432 \
    --username=omega_bootstrap --dbname="$target" --single-transaction --exit-on-error < "$data" \
    || omega_fail "Geri yükleme işlemi geri alındı. Ayrılmış hedef: $target"
printf 'Geri yükleme tamamlandı: %s\n' "$target"
