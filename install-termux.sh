#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if ! command -v pkg >/dev/null 2>&1 || [ "$(uname -o)" != Android ]; then
    printf '%s\n' 'Bu komut Termux içinde çalıştırılmalı.' >&2
    exit 1
fi
case "$(uname -m)" in
    aarch64|arm64) ;;
    *) printf '%s\n' 'Bu Termux adayının hedefi ARM64.' >&2; exit 1 ;;
esac
android_sdk=$(getprop ro.build.version.sdk)
case "$android_sdk" in
    ''|*[!0-9]*) printf '%s\n' 'Android API seviyesi okunamadı.' >&2; exit 1 ;;
esac
if [ "$android_sdk" -lt 26 ]; then
    printf '%s\n' 'Android 8.0 (API 26) veya üstü gerekir.' >&2
    exit 1
fi
if ! command -v python >/dev/null 2>&1; then
    pkg install -y python
fi
exec sh "$root/install.sh"
