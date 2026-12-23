@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Legacy Sensor v1.5.0 BETA - FULL V10.7 + PHONE COACH X FIX

echo ==================================================
echo Legacy Sensor v1.5.0 BETA
echo FULL V10.7 COMPAT + PHONE SCORING + COACH X FIX
echo ==================================================
echo.
echo This build keeps the old V10.7 skeleton/image/multi-player paths.
echo Phone coach X is applied AFTER Phone -> Kinect conversion.
echo.

set "SRC=FakeKinect10_V10_7_FULL_FEATURES.cpp"
set "DEF=Kinect10_x86_V10_7.def"
set "OUTDIR=dll_v15_coach_fix_x86"

if not exist "%SRC%" goto missing_src
if not exist "%DEF%" goto missing_def

set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if exist "%VSWHERE%" (
  for /f "usebackq tokens=*" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%I"
)
if defined VSROOT if exist "%VSROOT%\VC\Auxiliary\Build\vcvars32.bat" call "%VSROOT%\VC\Auxiliary\Build\vcvars32.bat"
if /I not "%VSCMD_ARG_TGT_ARCH%"=="x86" if defined VSROOT if exist "%VSROOT%\VC\Auxiliary\Build\vcvarsall.bat" call "%VSROOT%\VC\Auxiliary\Build\vcvarsall.bat" x86

where cl.exe >nul 2>nul
if errorlevel 1 goto no_cl

if not exist "%OUTDIR%" mkdir "%OUTDIR%"

echo [1/3] Compiling x86...
cl /nologo /EHsc /O2 /std:c++17 /c "%SRC%" /Fo"%OUTDIR%\Kinect10_v15_coach.obj"
if errorlevel 1 goto fail

echo.
echo [2/3] Linking Kinect10.dll...
link /nologo /DLL /MACHINE:X86 /DEF:"%DEF%" /OUT:"%OUTDIR%\Kinect10.dll" /IMPLIB:"%OUTDIR%\Kinect10.lib" "%OUTDIR%\Kinect10_v15_coach.obj"
if errorlevel 1 goto fail
if not exist "%OUTDIR%\Kinect10.dll" goto fail

echo.
echo [3/3] Verifying...
where dumpbin.exe >nul 2>nul
if not errorlevel 1 (
  dumpbin /headers "%OUTDIR%\Kinect10.dll" | findstr /i "machine"
  dumpbin /exports "%OUTDIR%\Kinect10.dll"
)

echo.
echo ==================================================
echo GOTOWE:
echo %OUTDIR%\Kinect10.dll
echo ==================================================
echo.
echo Copy ONLY this new Kinect10.dll into the same folder where
echo Legacy Sensor loads Kinect10.dll. Keep a backup of the old DLL.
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
echo [ERROR] x86 MSVC compiler not found.
echo Install Visual Studio Build Tools C++ or run this from an x86 Native Tools prompt.
pause
exit /b 1
:fail
echo [ERROR] Build failed.
pause
exit /b 1
