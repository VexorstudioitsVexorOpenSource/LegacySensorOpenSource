@echo off
setlocal EnableExtensions
cd /d "%~dp0"
color 0D
title Legacy Sensor V4 - Python dependency repair and rebuild

echo ===============================================================
echo  Legacy Sensor v1.7.0 BETA - V4 Python Environment Fix
 echo  Repairs ONLY missing Python package in selected build environment.
echo  Keeps Player Card, Customize, profiles, Kinect and assets intact.
echo ===============================================================
echo.

if not exist "REPAIR_AND_BUILD_V17_V4.bat" (
  echo [STOP] REPAIR_AND_BUILD_V17_V4.bat is missing.
  echo        Extract this FIX ZIP INTO your current LegacyWebcamKinect_v3_2 folder.
  pause
  exit /b 2
)

set "PYEXE=py"
set "PYARGS=-3.12"
set "PYCHOICE=Python launcher 3.12"
if exist ".venv\Scripts\python.exe" (
    set "PYEXE=%CD%\.venv\Scripts\python.exe"
    set "PYARGS="
    set "PYCHOICE=.venv"
) else if exist "venv\Scripts\python.exe" (
    set "PYEXE=%CD%\venv\Scripts\python.exe"
    set "PYARGS="
    set "PYCHOICE=venv"
) else if exist "env\Scripts\python.exe" (
    set "PYEXE=%CD%\env\Scripts\python.exe"
    set "PYARGS="
    set "PYCHOICE=env"
) else (
    py -3.12 --version >nul 2>nul
    if errorlevel 1 (
        set "PYARGS=-3.14"
        set "PYCHOICE=Python launcher 3.14"
    )
)

if not exist "LS_V4_PYTHON_DIAG" mkdir "LS_V4_PYTHON_DIAG"
echo [%DATE% %TIME%] Legacy Sensor V4 selected environment > "LS_V4_PYTHON_DIAG\environment.txt"
echo [PYTHON] Selected: %PYCHOICE%
echo [PYTHON] Executable: "%PYEXE%" %PYARGS%
"%PYEXE%" %PYARGS% -c "import sys; print('[PYTHON]', sys.executable); print('[VERSION]',sys.version); print('[PREFIX]',sys.prefix)"
if errorlevel 1 goto bad_python
"%PYEXE%" %PYARGS% -c "import sys; print('executable:',sys.executable); print('prefix:',sys.prefix); print('version:',sys.version)" >> "LS_V4_PYTHON_DIAG\environment.txt" 2>&1

echo.
echo [CHECK] Check cryptography in the SAME Python used by V4...
"%PYEXE%" %PYARGS% -c "import cryptography; print('[OK] cryptography',cryptography.__version__)"
if not errorlevel 1 goto verified

echo.
echo [FIX] cryptography is missing in this selected environment.
echo [FIX] Installing cryptography with this Python's pip (PyPI internet needed).
"%PYEXE%" %PYARGS% -m pip --version >nul 2>nul
if errorlevel 1 (
    echo [PIP] pip unavailable. Trying Python ensurepip...
    "%PYEXE%" %PYARGS% -m ensurepip --upgrade
    if errorlevel 1 goto bad_pip
)
"%PYEXE%" %PYARGS% -m pip install "cryptography>=43,<51"
if errorlevel 1 goto bad_install

:verified
echo.
echo [CHECK] Verify cryptography's X.509 and key generation imports...
"%PYEXE%" %PYARGS% -c "from cryptography import x509; from cryptography.hazmat.primitives import hashes, serialization; from cryptography.hazmat.primitives.asymmetric import rsa; print('[OK] HTTPS certificate dependencies available')"
if errorlevel 1 goto bad_import
"%PYEXE%" %PYARGS% -m pip show cryptography >> "LS_V4_PYTHON_DIAG\environment.txt" 2>&1

echo.
echo [SUCCESS] Selected V4 Python can now import cryptography.
echo [NEXT] Starting the ORIGINAL V4 preparation, HTTPS/WSS tests, EXE build and verification...
echo [INFO] Close any running Legacy Sensor EXE. Ports 8765 and 8766 need to be free.
echo.
call "%~dp0REPAIR_AND_BUILD_V17_V4.bat"
exit /b %ERRORLEVEL%

:bad_python
echo [STOP] Selected Python could not run; inspect your .venv / venv / env.
goto failure
:bad_pip
echo [STOP] pip could not be prepared in the selected Python.
goto failure
:bad_install
echo [STOP] Could not install cryptography in the selected Python. Check network / Python permissions.
goto failure
:bad_import
echo [STOP] cryptography was installed but the required X.509 imports failed.
goto failure
:failure
echo [HELP] Copy the output and LS_V4_PYTHON_DIAG\environment.txt for diagnosis.
pause
exit /b 1
