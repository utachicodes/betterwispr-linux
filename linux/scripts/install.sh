#!/bin/sh
# Install BetterWispr for Linux into the user data dir. No network, no root.
# The app is standard-library only, so this is a copy plus a launcher.
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SRC="$SCRIPT_DIR/../src/betterwispr_linux"
if [ ! -d "$SRC" ]; then
    echo "betterwispr-linux: source not found at $SRC" >&2
    exit 1
fi

DATA_HOME=${XDG_DATA_HOME:-"$HOME/.local/share"}
APP_HOME="$DATA_HOME/betterwispr-linux/app"
BIN_DIR="$HOME/.local/bin"

mkdir -p "$APP_HOME" "$BIN_DIR"
ICON_DIR="$DATA_HOME/icons/hicolor/scalable/apps"
mkdir -p "$ICON_DIR"
cp "$SCRIPT_DIR/../packaging/betterwispr-linux.svg" "$ICON_DIR/betterwispr-linux.svg"
rm -rf "$APP_HOME/betterwispr_linux"
cp -R "$SRC" "$APP_HOME/betterwispr_linux"

cat > "$BIN_DIR/betterwispr-linux" <<EOF
#!/bin/sh
PYTHONPATH="$APP_HOME\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m betterwispr_linux "\$@"
EOF
chmod +x "$BIN_DIR/betterwispr-linux"

echo "Installed betterwispr-linux to $BIN_DIR/betterwispr-linux"
case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) echo "Note: $BIN_DIR is not on your PATH. Add it, or call the full path." ;;
esac
echo "Next: betterwispr-linux doctor && betterwispr-linux download-model base"
