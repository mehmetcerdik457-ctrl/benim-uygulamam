#!/bin/sh
# Restart the local console from a separately verified prior release directory.
set -eu
if [ "$#" -lt 2 ]; then
    printf '%s\n' 'Kullanım: sh rollback.sh ESKİ_SÜRÜM_DİZİNİ SHA256SUMS_SHA256 [--port 8765]' >&2
    exit 2
fi
prior=$(CDPATH='' cd -- "$1" && pwd)
digest=$2
shift 2
case "$digest" in
    *[!0-9a-f]*|'') printf '%s\n' 'Geçersiz SHA-256 değeri.' >&2; exit 2 ;;
esac
if [ "${#digest}" -ne 64 ]; then
    printf '%s\n' 'SHA-256 64 onaltılık karakter olmalı.' >&2
    exit 2
fi
cd -- "$prior"
printf '%s  SHA256SUMS.txt\n' "$digest" | sha256sum -c --strict --status
sha256sum -c --strict --quiet SHA256SUMS.txt
sh install.sh
exec sh start.sh --local "$@"
