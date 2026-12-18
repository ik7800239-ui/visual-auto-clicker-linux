#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/home/israil/.gemini/antigravity-ide/scratch/visual-auto-clicker"
cd "$APP_DIR"

can_import_all() {
    "$1" -c "import tkinter, numpy, PIL.Image, PIL.ImageTk, mss, pynput" >/dev/null 2>&1
}

if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
    python3 -m venv "$APP_DIR/.venv"
fi

# Remove opencv-python-headless if previously installed (can trigger Illegal instruction on older CPUs).
"$APP_DIR/.venv/bin/pip" uninstall -y opencv-python-headless >/dev/null 2>&1 || true

# Check that core binary/GUI imports work without Illegal instruction (SIGILL) or missing tkinter.
if ! "$APP_DIR/.venv/bin/python" -c "import tkinter, numpy, PIL.Image, PIL.ImageTk" >/dev/null 2>&1; then
    echo "Installing baseline-CPU Debian/antiX packages (tkinter, numpy, Pillow)..."
    if command -v apt-get >/dev/null 2>&1; then
        sudo apt-get update
        sudo apt-get install -y python3-tk python3-numpy python3-pil python3-pil.imagetk python3-venv
    fi
    rm -rf "$APP_DIR/.venv"
    python3 -m venv --system-site-packages "$APP_DIR/.venv"
    "$APP_DIR/.venv/bin/pip" install mss pynput
fi

if ! can_import_all "$APP_DIR/.venv/bin/python"; then
    "$APP_DIR/.venv/bin/pip" install mss pynput
fi

"$APP_DIR/.venv/bin/python" -m unittest test_matcher.py

chmod +x "$APP_DIR/launch.sh"
if [ -f "$HOME/Desktop/visual-auto-clicker.desktop" ]; then
    chmod +x "$HOME/Desktop/visual-auto-clicker.desktop"
fi

echo "Setup and tests passed! You can now launch Visual Auto-Clicker from the Desktop shortcut."
