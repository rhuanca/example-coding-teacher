"""Pyodide (Python in the browser) for the kid's Run button: downloaded, not in git.

`teacher fetch-vendor` downloads the pinned release once, refuses it unless its
sha256 matches, and unpacks only the files the page needs into
web/static/vendor/pyodide-<version>/. deploy.sh runs it; a second run does nothing.
CodeMirror and sync-message are small and committed (see static/vendor/SHA256SUMS).
"""

import hashlib
import io
import tarfile
import urllib.request
from collections.abc import Callable
from pathlib import Path

PYODIDE_VERSION = "314.0.8"
PYODIDE_URL = ("https://github.com/pyodide/pyodide/releases/download/"
               f"{PYODIDE_VERSION}/pyodide-core-{PYODIDE_VERSION}.tar.bz2")
# Computed on first download (2026-12-09); the release page publishes no checksum.
PYODIDE_SHA256 = "ff3e5f9d9bc8e98ff30b99515535fc24d375994f47a978c61975d653e162ca37"
PYODIDE_FILES = ("pyodide.js", "pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm",
                 "python_stdlib.zip", "pyodide-lock.json", "package.json")

STATIC = Path(__file__).parent / "web" / "static"
PYODIDE_DIR = STATIC / "vendor" / f"pyodide-{PYODIDE_VERSION}"

Download = Callable[[str], bytes]


class VendorError(Exception):
    pass


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as response:
        return response.read()


def pyodide_ready(target: Path = PYODIDE_DIR) -> bool:
    return all((target / name).is_file() for name in PYODIDE_FILES)


def fetch_pyodide(target: Path = PYODIDE_DIR, download: Download = _download) -> bool:
    """Download and unpack Pyodide into `target`. False when it was already there.
    Raises VendorError, and writes nothing, when the checksum does not match."""
    if pyodide_ready(target):
        return False
    data = download(PYODIDE_URL)
    digest = hashlib.sha256(data).hexdigest()
    if digest != PYODIDE_SHA256:
        raise VendorError(f"Pyodide download has sha256 {digest}, expected {PYODIDE_SHA256}. "
                          "Nothing was written.")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as archive:
        members = {Path(m.name).name: m for m in archive.getmembers()
                   if m.isfile() and Path(m.name).name in PYODIDE_FILES}
        missing = set(PYODIDE_FILES) - set(members)
        if missing:
            raise VendorError(f"Pyodide archive lacks {', '.join(sorted(missing))}")
        target.mkdir(parents=True, exist_ok=True)
        for name, member in members.items():
            (target / name).write_bytes(archive.extractfile(member).read())
    return True
