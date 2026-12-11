#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
exec env -i PATH="$PATH" HOME="$HOME" \
    OMEGA_RUNTIME_DIR="${OMEGA_RUNTIME_DIR:-}" python -B -s "$root/backend/local_console.py" "$@"
