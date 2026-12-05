@echo off
rem Builds dist\Recast\Recast.exe (no Python needed to run it), then dist\RecastSetup.exe if Inno Setup
rem is installed (winget install JRSoftware.InnoSetup).
rem LibreOffice, Pandoc, FFmpeg and Tesseract are NOT bundled: the installer offers to install them.
cd /d "%~dp0"
".venv\Scripts\python.exe" -m pip install -q pyinstaller || exit /b 1
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --name Recast ^
    --icon assets\icon.ico --add-data "assets;assets" ^
    --collect-submodules converters --hidden-import shell --hidden-import gui ^
    --collect-all tkinterdnd2 --collect-all sv_ttk --collect-all pdf2docx ^
    --collect-all pillow_heif --collect-all pymupdf ^
    --exclude-module onnxruntime --exclude-module pymupdf.layout ^
    gui_qt.pyw || exit /b 1

rem Parts Recast never uses (about 150 MB): PyMuPDF's AI layout add-on, OpenCV's video module (FFmpeg does video),
rem Qt's software-OpenGL fallback and translations (the window is plain widgets, in English).
set "LIB=dist\Recast\_internal"
rmdir /s /q "%LIB%\pymupdf\layout" "%LIB%\pymupdf\mupdf-devel" "%LIB%\onnxruntime" "%LIB%\PySide6\translations" 2>nul
del /q "%LIB%\cv2\opencv_videoio_ffmpeg*.dll" "%LIB%\PySide6\opengl32sw.dll" 2>nul
echo Built: dist\Recast\Recast.exe

set "ISCC="
for %%p in ("%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe") do if exist %%p set "ISCC=%%~p"
if not defined ISCC (
    echo Inno Setup isn't installed, so no installer was made.
    exit /b 0
)
"%ISCC%" /Q installer\recast.iss || exit /b 1
echo Built: dist\RecastSetup.exe
