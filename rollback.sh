#!/bin/sh
# Launch the verified files of a prior local release.
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
exec python -I -B "$root/scripts/local_rollback.py" "$@"
