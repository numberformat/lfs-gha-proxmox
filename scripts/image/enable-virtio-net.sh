#!/usr/bin/env bash
# Apply to the generated jhalfs kernel recipe in the part4 builder.
set -euo pipefail
python3 - "$1" <<'PY'
from pathlib import Path
import re
import sys

recipes = list(Path(sys.argv[1]).glob('jhalfs/lfs-commands/chapter10/10*-kernel'))
if len(recipes) != 1:
    raise SystemExit('expected one generated jhalfs kernel recipe')
recipe = recipes[0]
commands = """
scripts/config --enable VIRTIO_PCI --enable VIRTIO_NET
make olddefconfig
grep -qx CONFIG_VIRTIO_PCI=y .config || exit 1
grep -qx CONFIG_VIRTIO_NET=y .config || exit 1"""
updated, count = re.subn(r'^[ \t]*make defconfig[ \t]*$', lambda line: line[0] + commands,
                         recipe.read_text(), flags=re.MULTILINE)
if count != 1:
    raise SystemExit('expected one make defconfig command in the generated kernel recipe')
recipe.write_text(updated)
PY
