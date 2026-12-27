@echo off
rem Runs the simple page on this PC. The hosted page's "Run locally" button downloads it and explains how to open it.
cd /d "%~dp0"
if not exist web\serve.py (
  echo Extract the whole ZIP first: right-click it and choose Extract All. Then open this file in the extracted folder.
  pause
  exit /b 1
)
set "python=python"
where /q py && set "python=py -3"
%python% -c "import sys; sys.exit(sys.version_info < (3, 9))" 2>nul
if errorlevel 1 (
  echo ScoreCheck needs Python 3.9 or later. Get it from https://www.python.org/downloads/, then open this file again.
  pause
  exit /b 1
)
echo Keep this window open while you use ScoreCheck. Close it to stop.
%python% web\serve.py site
pause
