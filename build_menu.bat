@echo off
rem Rebuilds the Windows 11 menu add-on (menu\FileConverterMenu.dll) and the package's placeholder exe
rem (menu\FileConverterMenu.exe), each with version details. Needs MinGW-w64 g++ and windres (e.g. from MSYS2).
rem Prebuilt copies are already included, so this is optional.
rem Not stripped (no -s): stripped static MinGW files look like packed malware to some antivirus programs.
cd /d "%~dp0menu"
windres menu.rc -O coff -o menu.res.o || exit /b 1
g++ -shared -O2 -static -o FileConverterMenu.dll menu.cpp menu.def menu.res.o -lole32 -luuid -lshell32 -lshlwapi || exit /b 1
windres stub.rc -O coff -o stub.res.o || exit /b 1
g++ -O2 -static -mwindows -o FileConverterMenu.exe stub.cpp stub.res.o || exit /b 1
del menu.res.o stub.res.o
echo Built menu\FileConverterMenu.dll and menu\FileConverterMenu.exe. Run install.bat to register them.
