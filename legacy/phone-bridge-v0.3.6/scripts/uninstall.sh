#!/usr/bin/env bash
set -euo pipefail
INSTALL_ROOT="${XDG_DATA_HOME:-$HOME/.local/share}/phone-bridge"
KEEP_CONFIG=0
[[ "${1:-}" == "--keep-config" ]] && KEEP_CONFIG=1
if [[ -x "$HOME/.local/bin/phone-bridge" ]]; then
  "$HOME/.local/bin/phone-bridge" stop 2>/dev/null || true
fi
rm -f "$HOME/.local/bin/phone-bridge"
rm -rf "$INSTALL_ROOT"
if [[ "$KEEP_CONFIG" != 1 ]]; then
  rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/phone-bridge"
fi
echo "phone-bridge désinstallé${KEEP_CONFIG:+}."
