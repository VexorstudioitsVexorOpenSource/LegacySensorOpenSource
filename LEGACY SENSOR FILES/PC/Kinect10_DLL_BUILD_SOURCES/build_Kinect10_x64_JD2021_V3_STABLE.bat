@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ==========================================
echo Kinect10 x64 JD2021 V3 STABLE
echo ==========================================
echo.

if not exist "FakeKinect10_x64_JD2021_V3_STABLE.cpp" (
    echo [ERROR] Missing FakeKinect10_x64_JD2021_V3_STABLE.cpp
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
    echo [ERROR] cl.exe not found
    echo Run from x64 Native Tools Command Prompt for VS
    pause
    exit /b 1
)

echo [1/3] Compiling optimized V3...
cl /nologo /EHsc /O2 /GL /c "FakeKinect10_x64_JD2021_V3_STABLE.cpp" /Fo"FakeKinect10_x64_JD2021_V3_STABLE.obj"
if errorlevel 1 goto fail

echo.
echo [2/3] Linking x64 DLL...
link /nologo /DLL /LTCG /OPT:REF /OPT:ICF /MACHINE:X64 /DEF:"Kinect10_x64.def" /OUT:"Kinect10.dll" "FakeKinect10_x64_JD2021_V3_STABLE.obj"
if errorlevel 1 goto fail

echo.
echo [3/3] Checking...
dumpbin /headers "Kinect10.dll" | findstr /i "machine"
dumpbin /exports "Kinect10.dll"

echo.
echo ==========================================
echo GOTOWE - Kinect10.dll JD2021 V3 STABLE
echo ==========================================
pause
exit /b 0

:fail
echo.
echo [ERROR] Build failed
pause
exit /b 1
