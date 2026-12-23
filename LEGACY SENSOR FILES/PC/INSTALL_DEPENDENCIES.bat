@echo off
setlocal
cd /d "%~dp0"
if not exist "requirements_v1_7_0_phone.txt" exit /b 2
py -m venv .buildenv
if errorlevel 1 exit /b 1
.buildenv\Scripts\python.exe -m pip install -r requirements_v1_7_0_phone.txt "cryptography>=43,<51" "pyinstaller==6.22.3"
exit /b %ERRORLEVEL%
