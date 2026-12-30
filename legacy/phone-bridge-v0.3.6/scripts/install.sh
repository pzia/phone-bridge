#!/usr/bin/env bash
set -euo pipefail

INSTALL_ROOT="${XDG_DATA_HOME:-$HOME/.local/share}/phone-bridge"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --install-root) INSTALL_ROOT="$2"; shift ;;
    -h|--help) echo "Usage: $0 [--install-root PATH]"; exit 0 ;;
    *) echo "Option inconnue: $1" >&2; exit 2 ;;
  esac
  shift
done

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="$(tr -d '[:space:]' < "$PROJECT_ROOT/VERSION")"
RELEASES="$INSTALL_ROOT/releases"
RELEASE_DIR="$RELEASES/$VERSION"
STAGING="$RELEASES/.$VERSION.staging-$$"
BIN_DIR="$HOME/.local/bin"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/phone-bridge"

command -v python3 >/dev/null || { echo "python3 est requis" >&2; exit 1; }
python3 - <<'PY'
import sys
if sys.version_info < (3, 11):
    raise SystemExit("Python 3.11 minimum requis")
PY

for cmd in bluetoothctl busctl pactl wpctl pw-dump pw-link; do
  command -v "$cmd" >/dev/null || { echo "$cmd est requis" >&2; exit 1; }
done

mkdir -p "$RELEASES" "$BIN_DIR" "$CONFIG_DIR"
rm -rf "$STAGING"
cp -a "$PROJECT_ROOT" "$STAGING"
rm -rf "$STAGING"/src/phone_bridge/__pycache__ "$STAGING"/tests/__pycache__
python3 -m compileall -q "$STAGING/src"
PYTHONPATH="$STAGING/src" python3 -m unittest discover -s "$STAGING/tests" -q
PYTHONPATH="$STAGING/src" python3 -m phone_bridge --version >/dev/null
rm -rf "$RELEASE_DIR"
mv "$STAGING" "$RELEASE_DIR"

if [[ ! -f "$CONFIG_DIR/profiles.toml" ]]; then
  cat > "$CONFIG_DIR/profiles.toml" <<'EOF'
# Profils phone-bridge.
# Utiliser: phone-bridge profile-add <nom> --phone MAC --audio bluetooth|pipewire ...
EOF
  chmod 600 "$CONFIG_DIR/profiles.toml"
fi

cat > "$BIN_DIR/phone-bridge.new" <<EOF
#!/usr/bin/env bash
set -euo pipefail
ROOT='$INSTALL_ROOT'
export PYTHONPATH="\$ROOT/current/src\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m phone_bridge "\$@"
EOF
chmod 755 "$BIN_DIR/phone-bridge.new"
mv -f "$BIN_DIR/phone-bridge.new" "$BIN_DIR/phone-bridge"

ln -sfn "releases/$VERSION" "$INSTALL_ROOT/.current.new"
mv -Tf "$INSTALL_ROOT/.current.new" "$INSTALL_ROOT/current"

PROFILE="$HOME/.profile"
MARKER='export PATH="$HOME/.local/bin:$PATH"'
if [[ ! -f "$PROFILE" ]] || ! grep -Fq "$MARKER" "$PROFILE"; then
  printf '\n# phone-bridge / user CLI\n%s\n' "$MARKER" >> "$PROFILE"
fi

"$BIN_DIR/phone-bridge" --version
cat <<EOF
Installation terminée.

Commande : $BIN_DIR/phone-bridge
Profils : $CONFIG_DIR/profiles.toml
Release : $RELEASE_DIR

Shell courant si nécessaire :
  export PATH="\$HOME/.local/bin:\$PATH"

Premiers tests :
  phone-bridge doctor
  phone-bridge devices
  phone-bridge controllers
  phone-bridge audio-endpoints
EOF
