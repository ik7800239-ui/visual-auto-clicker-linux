#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/home/israil/.gemini/antigravity-ide/scratch/visual-auto-clicker"
cd "$APP_DIR"

if [ -x "$APP_DIR/.venv/bin/python" ]; then
    exec "$APP_DIR/.venv/bin/python" "$APP_DIR/app.py"
else
    exec python3 "$APP_DIR/app.py"
fi
