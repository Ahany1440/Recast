"""Check for updates: the app's only use of the internet, and only when the button is clicked.
Asks GitHub for the latest release, downloads its RecastSetup.exe and checks it against the
SHA-256 GitHub lists for it before running it."""
import hashlib
import json
import sys
import tempfile
import urllib.request
from pathlib import Path

VERSION = "1.0.3"  # keep in step with AppVersion in installer/recast.iss
REPO = "Ahany1440/Recast"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases/latest"
FROZEN = getattr(sys, "frozen", False)  # the installed .exe can update itself; a source checkout uses git


def _num(v):
    return tuple(int(x) for x in v.lstrip("v").split(".") if x.isdigit())


def latest():
    """(version, download url, sha256) when GitHub has a newer release, else None."""
    req = urllib.request.Request(API, headers={"Accept": "application/vnd.github+json", "User-Agent": "Recast"})
    with urllib.request.urlopen(req, timeout=15) as r:
        rel = json.load(r)
    if _num(rel["tag_name"]) <= _num(VERSION):
        return None
    asset = next(a for a in rel["assets"] if a["name"] == "RecastSetup.exe")
    return rel["tag_name"].lstrip("v"), asset["browser_download_url"], asset.get("digest", "").removeprefix("sha256:")


def download(url, sha256):
    """Saves the installer to a temp folder; refuses it if it doesn't match GitHub's fingerprint."""
    if not url.startswith(f"https://github.com/{REPO}/releases/download/"):
        raise ValueError("unexpected download address")
    if not sha256:
        raise ValueError("GitHub didn't list a fingerprint for this download")
    path = Path(tempfile.mkdtemp(prefix="recast-update-")) / "RecastSetup.exe"
    h = hashlib.sha256()
    req = urllib.request.Request(url, headers={"User-Agent": "Recast"})
    with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
        while chunk := r.read(1 << 20):
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != sha256.lower():
        path.unlink()
        raise ValueError("the download doesn't match GitHub's fingerprint, so it wasn't run")
    return path
