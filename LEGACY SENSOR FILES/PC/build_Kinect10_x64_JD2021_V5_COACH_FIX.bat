@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo ==========================================
echo Kinect10 x64 JD2021 V5 COACH FIX
 echo ==========================================
if not exist "FakeKinect10_x64_JD2021_V5_COACH_FIX.cpp" (echo [ERROR] Missing source&pause&exit /b 1)
if not exist "Kinect10_x64.def" (echo [ERROR] Missing def&pause&exit /b 1)
where cl.exe >nul 2>&1
if errorlevel 1 (echo [ERROR] cl.exe not found&echo Run from x64 Native Tools Command Prompt for VS&pause&exit /b 1)
cl /nologo /EHsc /O2 /GL /c "FakeKinect10_x64_JD2021_V5_COACH_FIX.cpp" /Fo"FakeKinect10_x64_JD2021_V5_COACH_FIX.obj"
if errorlevel 1 goto fail
link /nologo /DLL /LTCG /OPT:REF /OPT:ICF /MACHINE:X64 /DEF:"Kinect10_x64.def" /OUT:"Kinect10.dll" "FakeKinect10_x64_JD2021_V5_COACH_FIX.obj"
if errorlevel 1 goto fail
echo.
echo GOTOWE - Kinect10.dll JD2021 V5 COACH FIX
dumpbin /headers "Kinect10.dll" | findstr /i "machine"
pause
exit /b 0
:fail
echo [ERROR] Build failed
pause
exit /b 1
