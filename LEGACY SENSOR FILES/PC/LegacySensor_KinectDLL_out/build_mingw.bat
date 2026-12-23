@echo off
rem Wymaga MinGW-w64 (np. w64devkit lub MSYS2) w PATH
i686-w64-mingw32-gcc -shared -O2 -o Kinect10.dll kinect10_stub.c kinect10.def -Wl,--kill-at
if errorlevel 1 (echo BLAD KOMPILACJI) else (echo GOTOWE: Kinect10.dll)
pause
