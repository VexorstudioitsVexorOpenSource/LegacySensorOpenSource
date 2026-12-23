@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ===============================================
echo JD2021 by Dreyn - Kinect10 V11 FAST COACH FIX
echo V5 latency baseline + depth-to-color map repair
echo ===============================================
echo.

set SRC=FakeKinect10_x64_JD2021_V11_FAST_COACH_COLOR_MAP_FIX.cpp
set DEF=Kinect10_x64.def
set OUTDIR=JD2021_V11_BUILD
set OUTDLL=%OUTDIR%\Kinect10.dll
set OBJ=%OUTDIR%\FakeKinect10_x64_JD2021_V11.obj

if not exist "%SRC%" (
  echo [ERROR] Missing %SRC%
  pause
  exit /b 1
)
if not exist "%DEF%" (
  echo [ERROR] Missing %DEF%
  pause
  exit /b 1
)

where cl.exe >nul 2>&1
if errorlevel 1 (
  echo [ERROR] cl.exe not found.
  echo Open: x64 Native Tools Command Prompt for VS 2022
  pause
  exit /b 1
)

if not exist "%OUTDIR%" mkdir "%OUTDIR%"

echo [1/3] Compiling V11...
cl /nologo /EHsc /O2 /GL /c "%SRC%" /Fo"%OBJ%"
if errorlevel 1 goto fail

echo.
echo [2/3] Linking x64 Kinect10.dll...
link /nologo /DLL /LTCG /OPT:REF /OPT:ICF /MACHINE:X64 /DEF:"%DEF%" /OUT:"%OUTDLL%" "%OBJ%"
if errorlevel 1 goto fail

echo.
echo [3/3] Checking architecture and exports...
dumpbin /headers "%OUTDLL%" | findstr /i "machine"
dumpbin /exports "%OUTDLL%"

echo.
echo ===============================================
echo GOTOWE
 echo DLL: %CD%\%OUTDLL%
echo ===============================================
echo.
echo IMPORTANT:
echo - This build is ONLY for JD2021 by Dreyn x64.
echo - Do NOT use it for regular Legacy Just Dance x86.
echo - Backup Dreyn's current Kinect10.dll before replacing it.
echo.
pause
exit /b 0

:fail
echo.
echo [ERROR] Build failed.
pause
exit /b 1
