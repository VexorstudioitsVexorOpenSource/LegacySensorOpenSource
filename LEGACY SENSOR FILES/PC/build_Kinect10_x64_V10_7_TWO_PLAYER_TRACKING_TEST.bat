@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ==================================================
echo Kinect10.dll x64 - V10.7 TWO PLAYER TRACKING TEST
echo ==================================================
echo.

set "SRC=FakeKinect10_V10_7_TWO_PLAYER_TRACKING_TEST.cpp"
set "DEF=Kinect10_x64_V10_7.def"
set "OUTDIR=dll_v10_7_two_player_test"

if not exist "%SRC%" goto missing_src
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

echo [1/3] Compiling x64 bridge...
cl /nologo /EHsc /O2 /std:c++17 /c "%SRC%" /Fo"%OUTDIR%\FakeKinect10_V10_7_x64.obj"
if errorlevel 1 goto fail

echo.
echo [2/3] Linking Kinect10.dll...
link /nologo /DLL /MACHINE:X64 /DEF:"%DEF%" ^
 /OUT:"%OUTDIR%\Kinect10.dll" ^
 /IMPLIB:"%OUTDIR%\Kinect10.lib" ^
 "%OUTDIR%\FakeKinect10_V10_7_x64.obj"
if errorlevel 1 goto fail

if not exist "%OUTDIR%\Kinect10.dll" goto fail

echo.
echo [3/3] Checking x64 architecture and exports...
where dumpbin.exe >nul 2>nul
if errorlevel 1 goto skip_dumpbin
dumpbin /headers "%OUTDIR%\Kinect10.dll" | findstr /i "machine"
echo.
dumpbin /exports "%OUTDIR%\Kinect10.dll"

:skip_dumpbin
echo.
echo ==================================================
echo GOTOWE - V10.7 TEST DLL
echo %OUTDIR%\Kinect10.dll
echo ==================================================
echo.
echo IMPORTANT:
echo 1. Make a backup of the currently working Kinect10.dll.
echo 2. Close Legacy and Legacy Sensor before replacing the DLL.
echo 3. Use this DLL only with the matching V10.7 app build.
echo 4. Keep 1 Player selected for the V10.6-compatible pipeline.
echo 5. Select 2 Players only for the new P1/P2 test.
echo.
pause
exit /b 0

:missing_src
echo [ERROR] Missing %SRC%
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
echo ==================================================
echo [ERROR] V10.7 DLL BUILD FAILED
echo ==================================================
pause
exit /b 1
