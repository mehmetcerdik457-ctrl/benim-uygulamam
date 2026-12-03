#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
exec python -I -B "$root/omega_runtime/operator_cli.py" "$@"
