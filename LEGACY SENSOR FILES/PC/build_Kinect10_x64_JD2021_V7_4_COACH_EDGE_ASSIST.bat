@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ================================================
echo Kinect10 x64 JD2021 by Dreyn - V7 4 COACH TEST
echo V4 stability + V5 TrackingID + Edge X Assist
echo ================================================
echo.

if not exist "FakeKinect10_x64_JD2021_V7_4_COACH_EDGE_ASSIST.cpp" (
  echo [ERROR] Missing V7 source file.
  pause
  exit /b 1
)
if not exist "Kinect10_x64.def" (
  echo [ERROR] Missing Kinect10_x64.def
  pause
  exit /b 1
)
where cl.exe >nul 2>&1
if errorlevel 1 (
  echo [ERROR] cl.exe not found.
  echo Open: x64 Native Tools Command Prompt for VS 2022
  echo Then cd to this folder and run this BAT again.
  pause
  exit /b 1
)

echo [1/3] Compiling V7...
cl /nologo /EHsc /O2 /GL /c "FakeKinect10_x64_JD2021_V7_4_COACH_EDGE_ASSIST.cpp" /Fo"FakeKinect10_x64_JD2021_V7_4_COACH_EDGE_ASSIST.obj"
if errorlevel 1 goto fail

echo.
echo [2/3] Linking Kinect10.dll...
link /nologo /DLL /LTCG /OPT:REF /OPT:ICF /MACHINE:X64 /DEF:"Kinect10_x64.def" /OUT:"Kinect10.dll" "FakeKinect10_x64_JD2021_V7_4_COACH_EDGE_ASSIST.obj"
if errorlevel 1 goto fail

echo.
echo [3/3] Checking x64 + exports...
dumpbin /headers "Kinect10.dll" | findstr /i "machine"
dumpbin /exports "Kinect10.dll"

echo.
echo ================================================
echo GOTOWE: Kinect10.dll
 echo TEST: JD2021 Dreyn - 4 coach selection screen
 echo LOG : LegacyWebcamKinect_JD2021_V7_4coach.log
 echo IMPORTANT: Keep your old working DLL as backup.
echo ================================================
pause
exit /b 0

:fail
echo.
echo [ERROR] Build failed.
pause
exit /b 1
