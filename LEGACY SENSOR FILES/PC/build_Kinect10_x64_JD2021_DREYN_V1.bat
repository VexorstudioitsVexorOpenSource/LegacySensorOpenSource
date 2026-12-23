@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ==============================================================
echo Kinect10.dll x64 - JD 2021 by Dreyn
echo V1 TWO PLAYER + COACH SELECTION TEST
echo ==============================================================
echo.
echo This build is ONLY for the 64-bit JD 2021 by Dreyn game.
echo It does not replace the x86 Kinect10.dll used by JD Legacy.
echo.

set "SRC=FakeKinect10_JD2021_DREYN_V1_TWO_PLAYER_COACH_TEST.cpp"
set "CORE=FakeKinect10_V10_7_TWO_PLAYER_TRACKING_TEST.cpp"
set "DEF=Kinect10_x64_JD2021_DREYN.def"
set "OUTDIR=dll_jd2021_dreyn_x64_v1_test"

if not exist "%SRC%" goto missing_src
if not exist "%CORE%" goto missing_core
if not exist "%DEF%" goto missing_def

where cl.exe >nul 2>nul
if not errorlevel 1 goto compiler_ready

set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if exist "%VSWHERE%" (
  for /f "usebackq tokens=*" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%I"
)
if defined VSROOT if exist "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat" (
  call "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat"
)

where cl.exe >nul 2>nul
if errorlevel 1 goto no_cl

:compiler_ready
if not exist "%OUTDIR%" mkdir "%OUTDIR%"

echo [1/3] Compiling the x64 JD2021 bridge...
cl /nologo /EHsc /O2 /std:c++17 /c "%SRC%" /Fo"%OUTDIR%\FakeKinect10_JD2021_DREYN_x64.obj"
if errorlevel 1 goto fail

echo.
echo [2/3] Linking Kinect10.dll...
link /nologo /DLL /MACHINE:X64 /DEF:"%DEF%" ^
 /OUT:"%OUTDIR%\Kinect10.dll" ^
 /IMPLIB:"%OUTDIR%\Kinect10.lib" ^
 "%OUTDIR%\FakeKinect10_JD2021_DREYN_x64.obj"
if errorlevel 1 goto fail

if not exist "%OUTDIR%\Kinect10.dll" goto fail

echo.
echo [3/3] Checking x64 architecture and Kinect exports...
where dumpbin.exe >nul 2>nul
if errorlevel 1 goto skip_dumpbin
echo.
dumpbin /headers "%OUTDIR%\Kinect10.dll" | findstr /i "machine"
echo.
dumpbin /exports "%OUTDIR%\Kinect10.dll"

:skip_dumpbin
echo.
echo ==============================================================
echo GOTOWE - JD 2021 BY DREYN x64 TEST DLL
echo %OUTDIR%\Kinect10.dll
echo ==============================================================
echo.
echo IMPORTANT:
echo 1. Make a backup of JD2021's current Kinect10.dll.
echo 2. Close JD2021 and Legacy Sensor before replacing the DLL.
echo 3. Copy this DLL ONLY to the JD 2021 by Dreyn game folder.
echo 4. Use Legacy Sensor v1.3.0 BETA.
echo 5. Enable Coach Selection Assist in Legacy Sensor.
echo 6. Test 1 Player first, then 2 Players - Experimental.
echo 7. Do NOT copy this x64 DLL to JD Legacy by DIEGUINHODG.
echo.
pause
exit /b 0

:missing_src
echo [ERROR] Missing %SRC%
pause
exit /b 1

:missing_core
echo [ERROR] Missing %CORE%
pause
exit /b 1

:missing_def
echo [ERROR] Missing %DEF%
pause
exit /b 1

:no_cl
echo [ERROR] Microsoft C++ x64 compiler was not found.
echo Install Visual Studio Build Tools with Desktop development with C++
echo or run this BAT from x64 Native Tools Command Prompt for VS 2022.
pause
exit /b 1

:fail
echo.
echo ==============================================================
echo [ERROR] JD2021 x64 DLL BUILD FAILED
echo ==============================================================
pause
exit /b 1
