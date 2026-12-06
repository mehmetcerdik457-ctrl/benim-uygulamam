#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# -ne 1 || "$1" == --help || "$1" == -h ]]; then
    printf 'Kullanım: %s <yeni-arşiv.dump>\n' "$0" >&2
    [[ $# -eq 1 ]]
    exit
fi

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
source "$root/scripts/local-postgres.sh"
archive="$1"
[[ ! -e "$archive" && ! -L "$archive" ]] || omega_fail "Hedef zaten var: $archive"
out_dir="$(dirname -- "$archive")"
[[ -d "$out_dir" ]] || omega_fail "Arşiv dizini bulunamadı: $out_dir"
omega_connect_local "$root"

partial="$(mktemp -- "$out_dir/.omega-dump.XXXXXXXX")"
trap 'rm -f -- "$partial"' EXIT
omega_db_exec pg_dump --no-password --host=/var/run/postgresql --port=5432 \
    --username=omega_bootstrap --dbname=omega_local --schema=schema4 --format=custom \
    | python3 -I "$root/scripts/omega_archive_snapshot.py" stream > "$partial"
omega_validate_dump "$partial"
ln -T -- "$partial" "$archive" || omega_fail "Arşiv yayımlanamadı: $archive"
printf 'Yedek hazır. SHA-256 doğrulaması\n'
sha256sum -- "$archive"
