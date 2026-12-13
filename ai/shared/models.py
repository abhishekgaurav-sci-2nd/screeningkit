"""Downloads model files once into AI_DATA_DIR/models, from pinned addresses, and checks them.

A file is only used if its SHA-256 matches the one written next to its address in the code. A download that does not match (an error
page, a changed upstream file, a tampered one) is deleted, never kept; a file already on disk that does not match is fetched again.
The download has a timeout, uses its own temporary file, and one lock per process, so two first requests cannot collide.
"""
from __future__ import annotations

import hashlib
import os
import socket
import threading
import urllib.request
from typing import Optional

from .config import AISettings

DOWNLOAD_TIMEOUT_SECONDS = 120
_LOCK = threading.Lock()


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def model_path(name: str, url: str, settings: AISettings = None, min_bytes: int = 10_000, sha256: Optional[str] = None) -> str:
    """The local path of model `name`, downloading it from `url` first if needed. With `sha256` the file is verified (always pass it)."""
    s = settings or AISettings.from_env()
    path = os.path.join(s.data_dir, "models", name)
    with _LOCK:
        if os.path.exists(path):
            if sha256 is None or _sha256(path) == sha256:
                return path
            os.remove(path)  # not the file we expect: fetch it again rather than use it
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.%d.%d.part" % (path, os.getpid(), threading.get_ident())
        old_timeout = socket.getdefaulttimeout()
        try:
            socket.setdefaulttimeout(DOWNLOAD_TIMEOUT_SECONDS)
            urllib.request.urlretrieve(url, tmp)
        finally:
            socket.setdefaulttimeout(old_timeout)
        try:
            if os.path.getsize(tmp) < min_bytes:
                raise RuntimeError("the download of %s looks wrong (too small); check the address or the network" % name)
            if sha256 is not None and _sha256(tmp) != sha256:
                raise RuntimeError("the download of %s does not match its expected SHA-256; it was not kept" % name)
        except Exception:
            os.remove(tmp)
            raise
        os.replace(tmp, path)
    return path
