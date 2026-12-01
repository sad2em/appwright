#!/bin/sh
# Appwright installer. Installs for your user only (no root needed) and adds it to your applications menu.
#   sh appwright-install.sh            install or update
#   sh appwright-install.sh --user     install for the current user (default unless you are root)
#   sh appwright-install.sh --system   install for everyone (uses sudo)
#   sh appwright-install.sh --uninstall
#   --yes   update without asking      --force   reinstall even if the same or an older version
set -eu
ID=io.github.appwright.Appwright
NEW_VERSION="@VERSION@"
NEW_BUILD="@BUILD@"
MODE=user; YES=0; FORCE=0
for arg in "$@"; do
  case "$arg" in
    --system) MODE=system ;;
    --user) MODE=user; FORCE_USER=1 ;;
    --uninstall) MODE=uninstall ;;
    --yes|-y) YES=1 ;;
    --force) FORCE=1 ;;
    *) echo "Usage: sh $0 [--user|--system|--uninstall] [--yes] [--force]"; exit 2 ;;
  esac
done

if [ "$(id -u)" -eq 0 ] && [ "$MODE" = user ] && [ -z "${FORCE_USER:-}" ]; then MODE=system; fi
if [ "$MODE" = system ] || { [ "$MODE" = uninstall ] && [ -f "/opt/appwright/.system" ]; }; then
  SYSTEM=1; APP=/opt/appwright; BIN=/usr/local/bin; DESK=/usr/local/share/applications; ICON=/usr/local/share/icons/hicolor/scalable/apps
  SUDO=""; [ "$(id -u)" -eq 0 ] || SUDO="sudo"
else
  SYSTEM=0; APP="${XDG_DATA_HOME:-$HOME/.local/share}/appwright"; BIN="$HOME/.local/bin"
  DESK="${XDG_DATA_HOME:-$HOME/.local/share}/applications"; ICON="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
  SUDO=""
fi

if [ "$MODE" = uninstall ]; then
  $SUDO rm -rf "$APP" "$BIN/appwright" "$DESK/$ID.desktop" "$ICON/$ID.svg"
  command -v update-desktop-database >/dev/null 2>&1 && $SUDO update-desktop-database "$DESK" >/dev/null 2>&1 || true
  echo "Appwright was removed. Your settings and trash in ~/.local/share/appwright-data are kept."
  exit 0
fi

# ---- already installed? compare versions and ask before replacing anything
OLD_VERSION=""; OLD_BUILD=0
if [ -f "$APP/appwright/__init__.py" ]; then
  OLD_VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$APP/appwright/__init__.py" | head -1)
  [ -f "$APP/BUILD" ] && OLD_BUILD=$(cat "$APP/BUILD" 2>/dev/null || echo 0)
fi
if [ -n "$OLD_VERSION" ] && [ "$FORCE" = 0 ]; then
  if [ "$OLD_VERSION" = "$NEW_VERSION" ]; then
    if [ "$OLD_BUILD" -ge "$NEW_BUILD" ] 2>/dev/null; then REL=same-or-newer; else REL=older; fi
    [ "$OLD_BUILD" -gt "$NEW_BUILD" ] 2>/dev/null && REL=newer
  elif [ "$(printf '%s\n%s\n' "$OLD_VERSION" "$NEW_VERSION" | sort -V | head -1)" = "$OLD_VERSION" ]; then REL=older
  else REL=newer; fi
  case "$REL" in
    same-or-newer) echo "Appwright $OLD_VERSION is already installed and up to date. (Use --force to reinstall.)"; exit 0 ;;
    newer) echo "A newer Appwright ($OLD_VERSION, build $OLD_BUILD) is already installed than this installer ($NEW_VERSION, build $NEW_BUILD). Nothing changed. (Use --force to downgrade.)"; exit 0 ;;
    older)
      echo "Appwright is already installed: $OLD_VERSION (build $OLD_BUILD)."
      echo "This installer has a newer one:  $NEW_VERSION (build $NEW_BUILD)."
      if [ "$YES" = 0 ]; then
        if ( : < /dev/tty ) 2>/dev/null; then
          printf "Update now? [Y/n] "; read -r ANS < /dev/tty || ANS=n
          case "$ANS" in ""|y|Y|yes|YES) ;; *) echo "Nothing changed."; exit 0 ;; esac
        else
          echo "Run again with --yes to update."; exit 0
        fi
      fi ;;
  esac
fi

command -v python3 >/dev/null 2>&1 || { echo "Python 3 is needed but wasn't found."; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)' || { echo "Python 3.9 or newer is needed."; exit 1; }

# the window needs GTK 4 and PyGObject; the command line works without them
GUI_OK=1
python3 -c 'import gi; gi.require_version("Gtk","4.0"); from gi.repository import Gtk' >/dev/null 2>&1 || GUI_OK=0

SELF="$0"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
LINE=$(grep -n '^__PAYLOAD_BELOW__$' "$SELF" | head -1 | cut -d: -f1)
tail -n +"$((LINE + 1))" "$SELF" | base64 -d | tar -xz -C "$TMP"

$SUDO rm -rf "$APP"
$SUDO mkdir -p "$APP" "$BIN" "$DESK" "$ICON"
$SUDO cp -r "$TMP/appwright/src/appwright" "$APP/"
$SUDO cp "$TMP/appwright/LICENSE" "$APP/"
echo "$NEW_BUILD" | $SUDO tee "$APP/BUILD" >/dev/null
[ "$SYSTEM" = 1 ] && $SUDO touch "$APP/.system"

$SUDO tee "$BIN/appwright" >/dev/null <<WRAP
#!/bin/sh
PYTHONPATH="$APP\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -c 'from appwright.cli import main; main()' "\$@"
WRAP
$SUDO chmod 755 "$BIN/appwright"
$SUDO cp "$TMP/appwright/data/$ID.svg" "$ICON/$ID.svg"
$SUDO tee "$DESK/$ID.desktop" >/dev/null <<DESKTOP
[Desktop Entry]
Type=Application
Name=Appwright
GenericName=App Manager
Comment=See, edit and remove the programs in your menu
Exec="$BIN/appwright" gui
Icon=$ID
Terminal=false
Categories=System;Settings;GTK;
Keywords=apps;menu;launcher;remove;uninstall;flatpak;snap;appimage;
StartupNotify=true
DESKTOP
command -v update-desktop-database >/dev/null 2>&1 && $SUDO update-desktop-database "$DESK" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && $SUDO gtk-update-icon-cache -q -t "$(dirname "$(dirname "$(dirname "$ICON")")")" >/dev/null 2>&1 || true

if [ -n "$OLD_VERSION" ]; then echo "Appwright updated: $OLD_VERSION → $NEW_VERSION."; fi
echo "Appwright is installed. Find it in your applications menu, or run: appwright"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Note: $BIN isn't in your PATH yet. Open a new terminal, or add it to your PATH, to use the 'appwright' command." ;; esac
if [ "$GUI_OK" = 0 ]; then
  echo
  echo "The window needs GTK 4 and PyGObject, which weren't found. Install them, then you're done:"
  echo "  Fedora:        sudo dnf install python3-gobject gtk4 polkit"
  echo "  Debian/Ubuntu: sudo apt install python3-gi gir1.2-gtk-4.0 policykit-1"
  echo "  Arch:          sudo pacman -S python-gobject gtk4 polkit"
fi
exit 0
