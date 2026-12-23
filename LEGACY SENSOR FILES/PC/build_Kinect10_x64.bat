@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Legacy Sensor - Kinect10 x64 V10.7 + Phone Coach X

echo ==================================================
echo Legacy Sensor - Kinect10 x64 build
echo V10.7 compatibility + phone skeleton + Coach X
echo ==================================================
echo.

echo This is the x64 variant of the supplied x86 fake Kinect DLL.
echo The C++ source is kept unchanged; only the export definition

echo and compiler/linker target are changed for 64-bit Windows.
echo.

set "SRC=FakeKinect10_V10_7_FULL_FEATURES.cpp"
set "DEF=Kinect10_x64_V10_7.def"
set "OUTDIR=dll_x64"

if not exist "%SRC%" goto missing_src
if not exist "%DEF%" goto missing_def

set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if exist "%VSWHERE%" (
  for /f "usebackq tokens=*" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%I"
)

if defined VSROOT if exist "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat" call "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat"
if /I not "%VSCMD_ARG_TGT_ARCH%"=="x64" if defined VSROOT if exist "%VSROOT%\VC\Auxiliary\Build\vcvarsall.bat" call "%VSROOT%\VC\Auxiliary\Build\vcvarsall.bat" x64

where cl.exe >nul 2>nul
if errorlevel 1 goto no_cl
where link.exe >nul 2>nul
if errorlevel 1 goto no_cl

if not exist "%OUTDIR%" mkdir "%OUTDIR%"

echo [1/3] Compiling x64...
cl /nologo /EHsc /O2 /std:c++17 /c "%SRC%" /Fo"%OUTDIR%\Kinect10_x64.obj"
if errorlevel 1 goto fail

echo.
echo [2/3] Linking Kinect10.dll x64...
link /nologo /DLL /MACHINE:X64 /DEF:"%DEF%" /OUT:"%OUTDIR%\Kinect10.dll" /IMPLIB:"%OUTDIR%\Kinect10.lib" "%OUTDIR%\Kinect10_x64.obj"
if errorlevel 1 goto fail
if not exist "%OUTDIR%\Kinect10.dll" goto fail

echo.
echo [3/3] Verifying PE machine type and exports...
where dumpbin.exe >nul 2>nul
if not errorlevel 1 (
  echo --- MACHINE ---
  dumpbin /headers "%OUTDIR%\Kinect10.dll" | findstr /i "machine"
  echo --- EXPORTS ---
  dumpbin /exports "%OUTDIR%\Kinect10.dll"
)

echo.
echo ==================================================
echo GOTOWE: %OUTDIR%\Kinect10.dll
echo Target: x64 / AMD64
echo ==================================================
echo.
echo IMPORTANT: this DLL is for a 64-bit process. If the Dreyn
echo Just Dance 2021 executable is 32-bit, Windows will NOT load
echo this x64 DLL; in that case the existing x86 DLL is required.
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
echo [ERROR] x64 MSVC compiler/linker not found.
echo Install Visual Studio Build Tools with C++ Desktop workload,
echo or run this BAT from an x64 Native Tools Command Prompt.
pause
exit /b 1
:fail
echo [ERROR] Build failed. See compiler/linker output above.
pause
exit /b 1
