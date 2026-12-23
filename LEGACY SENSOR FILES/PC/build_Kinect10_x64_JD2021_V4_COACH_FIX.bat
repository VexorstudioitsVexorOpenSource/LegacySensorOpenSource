@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ==========================================
echo Kinect10 x64 JD2021 V4 COACH FIX
echo ==========================================
echo.
if not exist "FakeKinect10_x64_JD2021_V4_COACH_FIX.cpp" (echo [ERROR] Missing source&pause&exit /b 1)
if not exist "Kinect10_x64.def" (echo [ERROR] Missing Kinect10_x64.def&pause&exit /b 1)
where cl.exe >nul 2>&1
if errorlevel 1 (echo [ERROR] cl.exe not found&echo Run from x64 Native Tools Command Prompt for VS&pause&exit /b 1)

echo [1/3] Compiling x64...
cl /nologo /EHsc /O2 /GL /c "FakeKinect10_x64_JD2021_V4_COACH_FIX.cpp" /Fo"FakeKinect10_x64_JD2021_V4_COACH_FIX.obj"
if errorlevel 1 goto fail

echo [2/3] Linking Kinect10.dll...
link /nologo /DLL /LTCG /OPT:REF /OPT:ICF /MACHINE:X64 /DEF:"Kinect10_x64.def" /OUT:"Kinect10.dll" "FakeKinect10_x64_JD2021_V4_COACH_FIX.obj"
if errorlevel 1 goto fail

echo [3/3] Checking x64 exports...
dumpbin /headers "Kinect10.dll" | findstr /i "machine"
dumpbin /exports "Kinect10.dll"
echo.
echo GOTOWE - Kinect10.dll JD2021 V4 COACH FIX
pause
exit /b 0

:fail
echo.
echo [ERROR] Build failed
pause
exit /b 1
