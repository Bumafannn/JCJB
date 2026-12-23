@echo off
setlocal
chcp 65001 >nul
title 停止 JadeWatch 后台监控
powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'watch\.py' }; if (-not $p) { Write-Host '当前没有检测到正在运行的 JadeWatch 后台进程。' } else { $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Write-Host ('已停止 JadeWatch 进程 (PID ' + $_.ProcessId + ')') } }"
pause
