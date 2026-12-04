#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
exec python -I -B "$root/omega_runtime/mcp_client.py" "$@"
