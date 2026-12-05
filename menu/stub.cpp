// FileConverterMenu.exe: the app entry a Windows package must name (AppxManifest.xml). It is never started:
// the package only exists to register the right-click menu in FileConverterMenu.dll.
#include <windows.h>

int WINAPI WinMain(HINSTANCE, HINSTANCE, LPSTR, int) { return 0; }
