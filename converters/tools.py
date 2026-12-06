"""Finds the external programs (LibreOffice, Pandoc, FFmpeg, Tesseract) and runs them."""
import functools
import glob
import os
import shutil
import subprocess


class MissingTool(Exception):
    pass


class ConversionError(Exception):
    pass


# "Smaller file" couldn't shrink it: not a failure, so the app shows this calmly (matched by text,
# since errors come back from the worker process as strings).
ALREADY_SMALL = "Already as small as it gets, so no copy was made."


# tool -> (display name, winget command, fallback locations when it is not on PATH)
SPECS = {
    "soffice": ("LibreOffice", "winget install TheDocumentFoundation.LibreOffice", [
        r"%ProgramFiles%\LibreOffice\program\soffice.exe",
        r"%ProgramFiles(x86)%\LibreOffice\program\soffice.exe",
    ]),
    "pandoc": ("Pandoc", "winget install JohnMacFarlane.Pandoc", [
        r"%LOCALAPPDATA%\Pandoc\pandoc.exe",
        r"%ProgramFiles%\Pandoc\pandoc.exe",
    ]),
    "ffmpeg": ("FFmpeg", "winget install Gyan.FFmpeg", [
        r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe",
        r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\ffmpeg.exe",
        r"C:\ffmpeg\bin\ffmpeg.exe",
    ]),
    "exiftool": ("ExifTool", "winget install OliverBetz.ExifTool", [
        r"%LOCALAPPDATA%\Programs\ExifTool\ExifTool.exe",
        r"%ProgramFiles%\ExifTool\ExifTool.exe",
    ]),
    "tesseract": ("Tesseract OCR", "winget install UB-Mannheim.TesseractOCR", [
        r"%ProgramFiles%\Tesseract-OCR\tesseract.exe",
        r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe",
    ]),
}


@functools.cache
def find(tool):
    found = shutil.which(tool)
    if found:
        return found
    for pattern in SPECS[tool][2]:
        hits = sorted(glob.glob(os.path.expandvars(pattern)))
        if hits:
            return hits[-1]  # newest version folder sorts last
    return None


def require(tool):
    path = find(tool)
    if not path:
        name, cmd, _ = SPECS[tool]
        raise MissingTool(f"{name} is not installed. Install it with:  {cmd}  then restart the app.")
    return path


def status():
    return {t: {"name": s[0], "install": s[1], "found": bool(find(t))} for t, s in SPECS.items()}


class Timeout(ConversionError):
    pass


def kill_tree(pid):
    # LibreOffice's soffice.exe starts soffice.bin; killing only the parent leaves it hanging.
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def run(args, timeout):
    p = subprocess.Popen([str(a) for a in args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p.pid)
        p.communicate()
        raise Timeout(f"Took longer than {int(timeout)} seconds and was stopped.")
    if p.returncode != 0:
        msg = (err or out).strip().splitlines()
        e = ConversionError(msg[-1] if msg else f"Program exited with code {p.returncode}.")
        e.log = err or out
        raise e
    return out


def ffmpeg(args, timeout):
    """run() for FFmpeg. Some downloaded videos switch their audio to a speaker layout FFmpeg can't
    resample ("2 channels (LFE+LFE2)"), usually in the last frames; retry calling it plain stereo."""
    try:
        return run(args, timeout)
    except ConversionError as e:
        if "2 channels (" not in getattr(e, "log", "") or "-an" in args:
            raise
        return run([*args[:-1], "-af", "channelmap=channel_layout=stereo", args[-1]], timeout)
