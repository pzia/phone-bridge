#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION")"
OUT="${1:-$(dirname "$ROOT")/phone-bridge-v$VERSION.zip}"
python3 - "$ROOT" "$OUT" <<'PY'
import hashlib, sys, zipfile
from pathlib import Path
root = Path(sys.argv[1]).resolve(); out = Path(sys.argv[2]).resolve()
version = (root / 'VERSION').read_text().strip(); prefix = f'phone-bridge-v{version}'
exclude = {'__pycache__', '.git', '.pytest_cache'}
with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for path in sorted(root.rglob('*')):
        if any(part in exclude for part in path.parts) or path.suffix == '.pyc':
            continue
        if path.is_file():
            z.write(path, Path(prefix) / path.relative_to(root))
digest = hashlib.sha256(out.read_bytes()).hexdigest()
out.with_suffix(out.suffix + '.sha256').write_text(f'{digest}  {out.name}\n')
print(out); print(digest)
PY
