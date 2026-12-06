import pytest

import updater


def test_version_compare():
    assert updater._num("v1.0.10") > updater._num("1.0.9") > updater._num("1.0")


def test_download_only_from_our_releases_and_needs_fingerprint():
    with pytest.raises(ValueError):
        updater.download("https://evil.example/RecastSetup.exe", "ab")
    with pytest.raises(ValueError):
        updater.download(f"https://github.com/{updater.REPO}/releases/download/v9/RecastSetup.exe", "")


def test_download_resumes_after_connection_drop(monkeypatch):
    import hashlib
    import io
    data = b"x" * 3000
    calls = []

    class Resp(io.BytesIO):
        def __init__(self, body, status, fail=False):
            super().__init__(body)
            self.status, self.fail = status, fail

        def read(self, n=-1):
            out = super().read(1000)
            if self.fail and self.tell() > 1000:
                raise ConnectionResetError(10054, "forcibly closed")
            return out

    def fake_urlopen(req, timeout):
        rng = req.get_header("Range")
        calls.append(rng)
        if rng is None:
            return Resp(data, 200, fail=True)
        start = int(rng.split("=")[1].rstrip("-"))
        return Resp(data[start:], 206)
    monkeypatch.setattr(updater.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(updater.time, "sleep", lambda s: None)
    path = updater.download(f"https://github.com/{updater.REPO}/releases/download/v9/RecastSetup.exe",
                            hashlib.sha256(data).hexdigest())
    assert path.read_bytes() == data and calls == [None, "bytes=1000-"]
