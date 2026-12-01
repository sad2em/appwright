#!/bin/sh
# Builds a .deb with only dpkg-deb (no network, no extra tools). Usage: packaging/build-deb.sh [outdir]
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-"$ROOT/dist"}
VER=$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml")
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
PYDIR="$STAGE/usr/lib/python3/dist-packages"
mkdir -p "$PYDIR" "$STAGE/usr/bin" "$STAGE/usr/share/applications" "$STAGE/usr/share/metainfo" \
         "$STAGE/usr/share/icons/hicolor/scalable/apps" "$STAGE/DEBIAN" "$STAGE/usr/share/doc/appwright"
cp -r "$ROOT/src/appwright" "$PYDIR/"
find "$PYDIR" -name __pycache__ -type d -prune -exec rm -rf {} +
printf '#!/bin/sh\nexec python3 -c "from appwright.cli import main; main()" "$@"\n' > "$STAGE/usr/bin/appwright"
chmod 755 "$STAGE/usr/bin/appwright"
cp "$ROOT/data/io.github.appwright.Appwright.desktop" "$STAGE/usr/share/applications/"
cp "$ROOT/data/io.github.appwright.Appwright.metainfo.xml" "$STAGE/usr/share/metainfo/"
cp "$ROOT/data/io.github.appwright.Appwright.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/"
cp "$ROOT/LICENSE" "$STAGE/usr/share/doc/appwright/copyright"
cat > "$STAGE/DEBIAN/control" <<CTL
Package: appwright
Version: $VER
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.9), python3-gi, gir1.2-gtk-4.0, policykit-1
Recommends: flatpak, snapd
Maintainer: Appwright contributors <appwright@example.invalid>
Description: See, edit and remove the programs in your menu
 One list for programs from your distribution, Flatpak, Snap, AppImage and
 custom launchers, with safe removal that shows what will go with a program.
CTL
find "$STAGE" -type d -exec chmod 755 {} +
mkdir -p "$OUT"
dpkg-deb --build --root-owner-group "$STAGE" "$OUT/appwright_${VER}_all.deb" >/dev/null
echo "$OUT/appwright_${VER}_all.deb"
