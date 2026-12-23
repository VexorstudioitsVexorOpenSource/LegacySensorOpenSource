@echo off
set "LEGACY_WEBAPP_URL="
setlocal
cd /d "%~dp0"
title Legacy Sensor v1.7.0 BETA - Source Test
set "PY="
for %%V in (3.12 3.11 3.10) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1
        if not errorlevel 1 set "PY=py -%%V"
    )
)
if not defined PY (
    echo ERROR: Python 3.10, 3.11 or 3.12 not found.
    pause
    exit /b 1
)
if not exist "assets\" (
    echo ERROR: Place this patch into your Legacy Sensor source folder with assets\.
    pause
    exit /b 1
)
%PY% LegacySensor_v1_7_0_BETA_PHONE_SENSOR.py
if errorlevel 1 (
    echo.
    echo Source startup failed. Check dependencies in requirements_v1_7_0_phone.txt
    pause
)
