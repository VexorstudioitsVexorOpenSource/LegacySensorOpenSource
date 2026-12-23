@echo off
setlocal
cd /d "%~dp0"
set "PY=py"
if exist ".buildenv\Scripts\python.exe" set "PY=.buildenv\Scripts\python.exe"
set "LS_SLIM="
"%PY%" -m PyInstaller --noconfirm --clean --distpath "dist_LITE" --workpath "build_LITE" "BUILD_LITE.spec"
exit /b %ERRORLEVEL%
