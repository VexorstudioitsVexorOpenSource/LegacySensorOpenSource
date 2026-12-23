@echo off
setlocal
cd /d "%~dp0"
echo ================================================
echo JD2021 by Dreyn - Kinect10 V9 LINEAR COACH ALIGNMENT
echo x64 TEST BUILD
 echo ================================================
where cl >nul 2>nul
if errorlevel 1 (
  echo [ERROR] cl.exe not found.
  echo Open "x64 Native Tools Command Prompt for VS 2022" and run this BAT again.
  pause
  exit /b 1
)
if exist build_v9 rmdir /s /q build_v9
mkdir build_v9
cl /nologo /EHsc /O2 /LD /Fe:build_v9\Kinect10.dll FakeKinect10_x64_JD2021_V9_LINEAR_COACH_ALIGNMENT.cpp /link /DEF:Kinect10_x64.def
if errorlevel 1 (
  echo.
  echo [ERROR] BUILD FAILED.
  pause
  exit /b 1
)
echo.
echo [OK] New DLL:
echo %CD%\build_v9\Kinect10.dll
echo.
echo TEST ONLY IN JD2021 BY DREYN x64.
echo Backup the old Kinect10.dll first.
pause
