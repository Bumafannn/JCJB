@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
title JadeWatch - AUG
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "watch.py" goto extract
if not exist "app.js" goto extract
if not exist "engine.py" goto extract
if not exist "decisions.py" goto extract
if not exist "messages.py" goto extract
if not exist "feeds.py" goto extract
if not exist "style.css" goto extract
if not exist "index.html" goto extract
set "MODE="
if /i "%~1"=="practice" set "MODE=--offline"
py -3 -c "import sys,sqlite3; sys.exit(0 if sys.version_info[:2]>=(3,10) else 1)" >nul 2>&1
if not errorlevel 1 goto launcher
for %%P in ("%USERPROFILE%\miniconda3\python.exe" "%USERPROFILE%\anaconda3\python.exe" "%LOCALAPPDATA%\miniconda3\python.exe" "%ProgramData%\miniconda3\python.exe" "%ProgramData%\anaconda3\python.exe" "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%LOCALAPPDATA%\Programs\Python\Python311\python.exe") do (
  if exist "%%~P" (
    "%%~P" -c "import sys,sqlite3; sys.exit(0 if sys.version_info[:2]>=(3,10) else 1)" >nul 2>&1
    if not errorlevel 1 (
      set "PYBIN=%%~P"
      goto conda
    )
  )
)
python -c "import sys,sqlite3; sys.exit(0 if sys.version_info[:2]>=(3,10) else 1)" >nul 2>&1
if not errorlevel 1 goto direct
echo 没有找到 Python 3.10 或更高版本。可使用已有的 Anaconda Prompt，或从官网安装 Python。
echo https://www.python.org/downloads/windows/
goto end
:launcher
py -3 -u watch.py %MODE%
goto end
:conda
"%PYBIN%" -u watch.py %MODE%
goto end
:direct
python -u watch.py %MODE%
goto end
:extract
echo 请先解压整个 JadeWatch 文件夹，再运行 Start.cmd。
:end
pause
