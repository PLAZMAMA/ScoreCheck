#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
runtime="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies"
if [ -d "$runtime/bin/override" ]; then export PATH="$PATH:$runtime/bin/override"; fi
for py in ".venv/bin/python" "$runtime/python/bin/python3" python3; do
  if "$py" -c 'import tkinter, pdfplumber, lxml.etree, PIL.ImageTk' 2>/dev/null; then
    exec "$py" scorecheck.py
  fi
done
echo "Python dependencies missing. See README.md for installation."
read -r -p "Press Return to close."
