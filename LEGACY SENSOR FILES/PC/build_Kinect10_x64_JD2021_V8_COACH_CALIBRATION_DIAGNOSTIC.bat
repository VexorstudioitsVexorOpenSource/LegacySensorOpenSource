@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo JD2021 by Dreyn - Kinect10 V8 COACH CALIBRATION DIAGNOSTIC
echo ============================================================
echo.
where cl >nul 2>&1
if errorlevel 1 (
  echo [ERROR] cl.exe not found.
  echo Open "x64 Native Tools Command Prompt for VS 2022" and run this BAT there.
  pause
  exit /b 1
)

if not exist "FakeKinect10_x64_JD2021_V8_COACH_CALIBRATION_DIAGNOSTIC.cpp" (
  echo [ERROR] Missing CPP source.
  pause
  exit /b 1
)
if not exist "Kinect10_x64.def" (
  echo [ERROR] Missing Kinect10_x64.def
  pause
  exit /b 1
)

echo [1/2] Compiling x64...
cl /nologo /EHsc /O2 /LD /DWIN32 /D_WINDOWS ^
  "FakeKinect10_x64_JD2021_V8_COACH_CALIBRATION_DIAGNOSTIC.cpp" ^
  /link /DEF:"Kinect10_x64.def" /OUT:"Kinect10.dll"
if errorlevel 1 goto fail

echo [2/2] DONE
echo.
echo Created: %CD%\Kinect10.dll
echo Log after test: LegacyWebcamKinect_JD2021_V8_coach_calibration.log
echo.
pause
exit /b 0

:fail
echo.
echo [ERROR] BUILD FAILED
pause
exit /b 1
