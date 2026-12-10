#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export PYTHONPATH="$ROOT/live-build/config/includes.chroot/usr/local/lib/clouddesk:$ROOT/live-build/config/includes.chroot/usr/lib/python3/dist-packages${PYTHONPATH:+:$PYTHONPATH}"
python3 -m unittest discover -s "$ROOT/live-build/tests" -v
sh -n "$ROOT/live-build/build-iso.sh"
python3 - "$ROOT" <<'PY'
import ast, pathlib, sys
root=pathlib.Path(sys.argv[1])
for p in root.glob('live-build/config/includes.chroot/**/*.py'):
    ast.parse(p.read_text(encoding='utf-8'), filename=str(p))
print('Python syntax: OK')
PY
echo "Shell syntax: OK"
