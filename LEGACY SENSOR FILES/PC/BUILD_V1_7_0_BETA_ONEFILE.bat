@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Legacy Sensor v1.7.0 BETA - build

set "APPNAME=Legacy Sensor by ItsVexor v1.7.0 BETA"
set "ENTRY=LegacySensor_v1_7_0_BETA_PHONE_SENSOR.py"
set "SPEC=Legacy_Sensor_v1_7_0_BETA_ONEFILE.spec"
set "REQ=requirements_v1_7_0_phone.txt"

echo ============================================================
echo %APPNAME%
echo ONEFILE BUILD - ALL ASSETS / WEBAPP / MODEL / ICON EMBEDDED
echo ============================================================
echo.

rem ---------- required files ----------
if not exist "%ENTRY%" ( echo ERROR: %ENTRY% not found. & goto fail )
if not exist "%SPEC%"  ( echo ERROR: %SPEC% not found. & goto fail )
if not exist "version_info_v1_7_0.py" ( echo ERROR: version_info_v1_7_0.py not found. & goto fail )
if not exist "assets\" ( echo ERROR: assets\ folder is missing. & goto fail )
if not exist "phone_sensor_webapp\" echo WARNING: phone_sensor_webapp\ folder is missing - only webapp.html / webapp_local.html will be embedded.
if not exist "webapp_local.html" echo WARNING: webapp_local.html not found - local Phone Sensor may not work.

set "ICONFILE="
if exist "legacy_sensor.ico" set "ICONFILE=legacy_sensor.ico"
if not defined ICONFILE if exist "LegacySensor.ico" set "ICONFILE=LegacySensor.ico"
if not defined ICONFILE ( echo ERROR: icon not found. Put legacy_sensor.ico in this folder. & goto fail )
echo Icon: %ICONFILE%

rem ---------- pick Python (MediaPipe needs 3.10 - 3.12) ----------
set "PY="
for %%V in (3.12 3.11 3.10) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>&1
    if not errorlevel 1 set "PY=py -%%V"
  )
)
if not defined PY (
  where py >nul 2>&1
  if errorlevel 1 ( echo ERROR: Python launcher ^(py^) not found. & goto fail )
  set "PY=py -3"
  echo WARNING: Python 3.10-3.12 not found, using the default Python. MediaPipe may not import there.
)
echo Python: %PY%
%PY% -c "import sys; print(sys.version)"

rem ---------- dependencies ----------
echo.
echo Installing / checking dependencies...
if exist "%REQ%" ( %PY% -m pip install -r "%REQ%" ) else ( %PY% -m pip install PySide6 mediapipe numpy "qrcode[pil]" websockets cryptography )
if errorlevel 1 goto fail
%PY% -m pip install --upgrade pyinstaller pyinstaller-hooks-contrib
if errorlevel 1 goto fail

echo.
echo Checking that MediaPipe imports...
%PY% -c "import mediapipe as mp; from mediapipe.tasks.python import vision; print('MediaPipe OK', mp.__version__)"
if errorlevel 1 (
  echo MediaPipe does not import in this Python. Without it Start Sensor cannot work. Use Python 3.10-3.12.
  goto fail
)

rem ---------- the source must compile before we spend minutes on PyInstaller ----------
%PY% -m py_compile "%ENTRY%" phone_sensor_module.py seasonal_theme.py legacy_v17_welcome.py legacy_v17_studio.py party_master_ui.py party_bot_manager.py party_sensor_monitor.py
if errorlevel 1 ( echo ERROR: a source file does not compile. See above. & goto fail )

rem ---------- build ----------
echo.
echo Cleaning previous build...
rem Keep prior versions' build/dist folders intact: use PyInstaller's dedicated v1.7 paths.
if not exist build_v17 mkdir build_v17
if not exist dist_v17 mkdir dist_v17

echo.
echo Building ONEFILE ^(a few minutes^)...
%PY% -m PyInstaller --noconfirm --clean --workpath build_v17 --distpath dist_v17 "%SPEC%"
if errorlevel 1 goto fail

if not exist "dist_v17\%APPNAME%.exe" ( echo ERROR: exe was not created. & goto fail )

rem refresh the Windows icon cache so the new icon shows right away
ie4uinit.exe -show >nul 2>&1

echo.
echo ============================================================
echo BUILD OK
echo ============================================================
echo dist_v17\%APPNAME%.exe
for %%F in ("dist_v17\%APPNAME%.exe") do echo Size: %%~zF bytes
echo.
echo Embedded: assets\, phone_sensor_webapp\, models\ ^(if present^), webapp*.html, tracker_config.json,
echo           dance background, menu music, icon %ICONFILE%, PySide6, MediaPipe, version info 1.7.0 BETA.
echo Optional Locker Room graphics: put NOWE ASSESTY.zip NEXT TO the EXE in dist_v17.
echo Settings are saved in %%LOCALAPPDATA%%\LegacySensorByItsVexor\ ^(they survive restarts^).
echo If Explorer still shows an old icon: rename the exe once or restart Explorer ^(icon cache^).
echo.
pause
exit /b 0

:fail
echo.
echo ============================================================
echo BUILD FAILED - read the message above
echo ============================================================
pause
exit /b 1
