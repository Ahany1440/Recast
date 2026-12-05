import pytest

import updater


def test_version_compare():
    assert updater._num("v1.0.10") > updater._num("1.0.9") > updater._num("1.0")


def test_download_only_from_our_releases_and_needs_fingerprint():
    with pytest.raises(ValueError):
        updater.download("https://evil.example/RecastSetup.exe", "ab")
    with pytest.raises(ValueError):
        updater.download(f"https://github.com/{updater.REPO}/releases/download/v9/RecastSetup.exe", "")
