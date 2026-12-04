#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ "${1:-}" = "--local" ]; then
    shift
    exec sh "$root/scripts/local-console.sh" start "$@"
fi
exec python "$root/backend/server.py" "$@"
