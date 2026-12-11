#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
python -c 'import sys; sys.version_info >= (3, 11) or sys.exit("Python 3.11 veya üstü gerekir")'
python "$root/scripts/omega_acceptance_gate.py" --manifest "$root/evidence/omega-100-acceptance.json" >/dev/null
printf '%s\n' 'Yerel konsol hazır. Başlatmak için: sh start.sh --local'
