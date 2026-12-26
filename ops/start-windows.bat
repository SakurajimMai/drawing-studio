@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
set "PS_SCRIPT=%~dp0start-windows.ps1"
if not exist "%PS_SCRIPT%" set "PS_SCRIPT=%~dp0ops\start-windows.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
  echo.
  echo [Drawing Studio] 启动失败（退出码 %EXIT_CODE%），请检查上方报错信息。
  pause
)
exit /b %EXIT_CODE%
