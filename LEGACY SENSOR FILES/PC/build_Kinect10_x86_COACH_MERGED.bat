@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo ==================================================
echo Legacy Sensor - Kinect10.dll x86 COACH MERGED BUILD
echo (stary dzialajacy scoring/two-player + dopisany coach switch)
echo ==================================================
echo.
set "SRC=FakeKinect10_V10_7_COACH_MERGED.cpp"
set "DEF=Kinect10_x86_V10_7.def"
set "OUTDIR=dll_coach_merged_x86"
if not exist "%SRC%" goto missing_src
if not exist "%DEF%" goto missing_def
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if exist "%VSWHERE%" for /f "usebackq tokens=*" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%I"
if defined VSROOT if exist "%VSROOT%\VC\Auxiliary\Build\vcvars32.bat" (call "%VSROOT%\VC\Auxiliary\Build\vcvars32.bat" & goto compiler_ready)
if defined VSROOT if exist "%VSROOT%\VC\Auxiliary\Build\vcvarsall.bat" (call "%VSROOT%\VC\Auxiliary\Build\vcvarsall.bat" x86 & goto compiler_ready)
if /I "%VSCMD_ARG_TGT_ARCH%"=="x86" goto compiler_ready
goto no_cl
:compiler_ready
where cl.exe >nul 2>nul
if errorlevel 1 goto no_cl
if not exist "%OUTDIR%" mkdir "%OUTDIR%"
echo [1/2] Compiling x86 Coach Merged bridge...
cl /nologo /EHsc /O2 /std:c++17 /c "%SRC%" /Fo"%OUTDIR%\FakeKinect10_V10_7_COACH_MERGED_x86.obj"
if errorlevel 1 goto fail
echo [2/2] Linking Kinect10.dll x86...
link /nologo /DLL /MACHINE:X86 /DEF:"%DEF%" /OUT:"%OUTDIR%\Kinect10.dll" /IMPLIB:"%OUTDIR%\Kinect10.lib" "%OUTDIR%\FakeKinect10_V10_7_COACH_MERGED_x86.obj"
if errorlevel 1 goto fail
if not exist "%OUTDIR%\Kinect10.dll" goto fail
echo.
echo GOTOWE: %OUTDIR%\Kinect10.dll
echo.
echo Zamknij Legacy + Legacy Sensor przed podmiana DLL.
echo Zachowaj backup starego (dzialajacego) Kinect10.dll.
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
echo [ERROR] Microsoft C++ x86 compiler environment not found.
pause
exit /b 1
:fail
echo [ERROR] Build failed.
pause
exit /b 1
