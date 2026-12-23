@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ==================================================
echo Kinect10.dll x86 - V10.7 TWO PLAYER TRACKING TEST
echo ==================================================
echo.
echo Legacy.exe uses a 32-bit Kinect10.dll.
echo This build intentionally targets x86, not x64.
echo.

set "SRC=FakeKinect10_V10_7_TWO_PLAYER_TRACKING_TEST.cpp"
set "DEF=Kinect10_x86_V10_7.def"
set "OUTDIR=dll_v10_7_two_player_test_x86"

if not exist "%SRC%" goto missing_src
if not exist "%DEF%" goto missing_def

set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if exist "%VSWHERE%" (
  for /f "usebackq tokens=*" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%I"
)

if defined VSROOT if exist "%VSROOT%\VC\Auxiliary\Build\vcvars32.bat" (
  call "%VSROOT%\VC\Auxiliary\Build\vcvars32.bat"
  goto compiler_ready
)

if defined VSROOT if exist "%VSROOT%\VC\Auxiliary\Build\vcvarsall.bat" (
  call "%VSROOT%\VC\Auxiliary\Build\vcvarsall.bat" x86
  goto compiler_ready
)

if /I "%VSCMD_ARG_TGT_ARCH%"=="x86" goto compiler_ready
goto no_cl

:compiler_ready
where cl.exe >nul 2>nul
if errorlevel 1 goto no_cl

if not exist "%OUTDIR%" mkdir "%OUTDIR%"

echo [1/3] Compiling x86 bridge...
cl /nologo /EHsc /O2 /std:c++17 /c "%SRC%" /Fo"%OUTDIR%\FakeKinect10_V10_7_x86.obj"
if errorlevel 1 goto fail

echo.
echo [2/3] Linking 32-bit Kinect10.dll...
link /nologo /DLL /MACHINE:X86 /DEF:"%DEF%" ^
 /OUT:"%OUTDIR%\Kinect10.dll" ^
 /IMPLIB:"%OUTDIR%\Kinect10.lib" ^
 "%OUTDIR%\FakeKinect10_V10_7_x86.obj"
if errorlevel 1 goto fail

if not exist "%OUTDIR%\Kinect10.dll" goto fail

echo.
echo [3/3] Checking architecture and exports...
where dumpbin.exe >nul 2>nul
if errorlevel 1 goto skip_dumpbin
dumpbin /headers "%OUTDIR%\Kinect10.dll" | findstr /i "machine"
echo.
dumpbin /exports "%OUTDIR%\Kinect10.dll"

:skip_dumpbin
echo.
echo ==================================================
echo GOTOWE - V10.7 TEST DLL x86
echo %OUTDIR%\Kinect10.dll
echo ==================================================
echo.
echo IMPORTANT:
echo 1. The output must report machine x86 / 14C.
echo 2. Close Legacy and Legacy Sensor before replacing Kinect10.dll.
echo 3. Keep the original working DLL as a backup.
echo 4. Do NOT use the earlier x64 test DLL with Legacy.exe.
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
echo [ERROR] Microsoft C++ x86 compiler environment was not found.
echo Install Visual Studio Build Tools with Desktop development with C++.
echo You can also run this BAT from x86 Native Tools Command Prompt for VS 2022.
pause
exit /b 1

:fail
echo.
echo ==================================================
echo [ERROR] V10.7 x86 DLL BUILD FAILED
echo ==================================================
pause
exit /b 1
