@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
title JadeWatch - 后台监控（无浏览器）
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "SILENT=0"
if /i "%~1"=="silent" set "SILENT=1"
if not exist "watch.py" goto extract
if not exist "notify.py" goto extract
if not exist "engine.py" goto extract
if not exist "decisions.py" goto extract
if not exist "messages.py" goto extract
if not exist "feeds.py" goto extract
py -3 -c "import sys,sqlite3; sys.exit(0 if sys.version_info[:2]>=(3,10) else 1)" >nul 2>&1
if not errorlevel 1 goto launcher
for %%P in ("%USERPROFILE%\miniconda3\python.exe" "%USERPROFILE%\anaconda3\python.exe" "%LOCALAPPDATA%\miniconda3\python.exe" "%ProgramData%\miniconda3\python.exe" "%ProgramData%\anaconda3\python.exe" "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" "%LOCALAPPDATA%\Programs\Python\Python310\python.exe") do (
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
if "%SILENT%"=="0" (
  echo 没有找到 Python 3.10 或更高版本。请先安装 Python 并勾选 Add python.exe to PATH。
  echo https://www.python.org/downloads/windows/
)
goto end
:launcher
py -3 -u watch.py --no-browser
goto end
:conda
"%PYBIN%" -u watch.py --no-browser
goto end
:direct
python -u watch.py --no-browser
goto end
:extract
if "%SILENT%"=="0" echo 请先解压整个 JadeWatch 文件夹，再运行本脚本。
:end
if "%SILENT%"=="0" pause
