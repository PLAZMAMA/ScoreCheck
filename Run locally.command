#!/bin/bash
# Runs the simple page on this Mac. The hosted page's "Run locally" button downloads it and explains how to open it.
cd "$(dirname "$0")" || exit 1
if python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
  echo "Keep this window open while you use ScoreCheck. Close it to stop."
  exec python3 web/serve.py site
fi
echo
echo "ScoreCheck needs Python 3.9 or later."
echo "If your Mac offers to install the command line developer tools, accept: they include it."
echo "Otherwise get it from https://www.python.org/downloads/. Then open this file again."
read -r -p "Press Return to close."
