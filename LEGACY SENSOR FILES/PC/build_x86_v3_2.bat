@echo off
setlocal
cd /d "%~dp0"

set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
for /f "usebackq tokens=*" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%I"

if not defined VSROOT (
  echo [ERROR] Brak Visual C++ x86.
  pause
  exit /b 1
)

call "%VSROOT%\VC\Auxiliary\Build\vcvars32.bat"
if errorlevel 1 exit /b 1

if not exist build mkdir build

echo [1/2] Kompilacja Kinect10.dll v3.2...
cl /nologo /EHsc /O2 /MD /LD /DWIN32 /D_WINDOWS FakeKinect10_v8_FULL_WEBCAM_PREVIEW.cpp ^
  /link /DEF:Kinect10.def /OUT:build\Kinect10.dll /MACHINE:X86

if errorlevel 1 (
  echo.
  echo [ERROR] Kompilacja nieudana.
  pause
  exit /b 1
)

echo [2/2] Gotowe.
echo.
echo ==============================================
echo GOTOWE: build\Kinect10.dll
echo ==============================================
pause
