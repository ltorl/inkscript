#!/usr/bin/env sh
# Nibwright installer. Run it from a copy of this folder:
#
#   ./install.sh               install
#   ./install.sh --uninstall   remove
#
# Environment variables (all optional):
#   NIBWRIGHT_HOME     install location                 (default: ~/.nibwright)
#   NIBWRIGHT_BIN_DIR  where the `nibwright` link goes  (default: ~/.local/bin)
#   NIBWRIGHT_PYTHON   Python interpreter to use        (default: python3)
set -eu

HOME_DIR="${NIBWRIGHT_HOME:-$HOME/.nibwright}"
BIN_DIR="${NIBWRIGHT_BIN_DIR:-$HOME/.local/bin}"
PYTHON="${NIBWRIGHT_PYTHON:-python3}"
SRC="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"

say()  { printf '==> %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die()  { printf 'error: %s\n' "$*" >&2; exit 1; }

if [ "${1:-}" = "--uninstall" ]; then
    if [ -L "$BIN_DIR/nibwright" ]; then rm -f "$BIN_DIR/nibwright"; fi
    rm -rf "$HOME_DIR/venv"
    rmdir "$HOME_DIR" 2>/dev/null || true
    rm -rf "${XDG_CACHE_HOME:-$HOME/.cache}/nibwright"
    say "Nibwright uninstalled."
    exit 0
fi

[ -f "$SRC/pyproject.toml" ] || die "run this script from the nibwright folder."
command -v "$PYTHON" >/dev/null 2>&1 || die "$PYTHON not found. Install Python 3.9 or newer."
"$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || die "Python 3.9 or newer is required."
"$PYTHON" -c 'import venv, ensurepip' >/dev/null 2>&1 || die "The Python 'venv' module is missing. On Debian/Ubuntu: sudo apt install python3-venv"

say "Installing into $HOME_DIR"
mkdir -p "$HOME_DIR" "$BIN_DIR"
[ -x "$HOME_DIR/venv/bin/python" ] || "$PYTHON" -m venv "$HOME_DIR/venv" || die "could not create a virtual environment."
"$HOME_DIR/venv/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade "$SRC" pyyaml || die "pip install failed."
"$HOME_DIR/venv/bin/python" -m pip install --quiet --disable-pip-version-check --force-reinstall --no-deps "$SRC" || die "pip install failed."
ln -sf "$HOME_DIR/venv/bin/nibwright" "$BIN_DIR/nibwright"

say "Compiling the drawing core (a few seconds)"
"$BIN_DIR/nibwright" build || warn "the core could not be compiled; run 'nibwright doctor' for details."

say "Installed: $BIN_DIR/nibwright"
case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) warn "$BIN_DIR is not on your PATH. Add this line to your shell profile:"
       printf '    export PATH="%s:$PATH"\n' "$BIN_DIR" ;;
esac
printf '\n  Try:           nibwright new page.json --template page && nibwright render page.json\n'
printf '  For AI agents: nibwright skill --install\n\n'
