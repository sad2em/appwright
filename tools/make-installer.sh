#!/bin/sh
# Builds one self-contained installer: dist/appwright-install.sh (the program is embedded inside it).
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT/dist"; mkdir -p "$OUT"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/appwright"
cp -r "$ROOT/src" "$ROOT/data" "$ROOT/LICENSE" "$ROOT/README.md" "$TMP/appwright/"
find "$TMP" -name __pycache__ -type d -prune -exec rm -rf {} +
tar -C "$TMP" -czf "$TMP/payload.tgz" appwright
VER=$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml")
BUILD=$(date -u +%Y%m%d%H%M%S)
sed -e "s/@VERSION@/$VER/" -e "s/@BUILD@/$BUILD/" "$ROOT/packaging/installer-head.sh" > "$OUT/appwright-install.sh"
echo "__PAYLOAD_BELOW__" >> "$OUT/appwright-install.sh"
base64 "$TMP/payload.tgz" >> "$OUT/appwright-install.sh"
chmod +x "$OUT/appwright-install.sh"
echo "$OUT/appwright-install.sh"
