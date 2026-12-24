"""Encrypts secrets before they go into the database. The key is a file that never goes into a backup."""
from __future__ import annotations

import base64
import os
import secrets
import tempfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class Unreadable(ValueError):
    """Sealed with another key, or damaged."""


class Vault:
    def __init__(self, path: Path):
        self._path = path

    def _key(self) -> bytes:
        try:
            key = self._path.read_bytes()
        except FileNotFoundError:
            # Written next to it first, so the file is never half there. Link, not replace: an existing key always wins.
            handle, partial = tempfile.mkstemp(dir=self._path.parent, prefix=".key-")
            with os.fdopen(handle, "wb") as file:
                file.write(secrets.token_bytes(32))
                file.flush()
                os.fsync(file.fileno())
            try:
                os.link(partial, self._path)
            except FileExistsError:
                pass
            finally:
                os.unlink(partial)
            key = self._path.read_bytes()
        if len(key) != 32:
            raise Unreadable("the key file is damaged")
        return key

    def seal(self, value: str, purpose: str) -> str:
        """`purpose` ties the result to its place, so it can't be swapped with another secret."""
        nonce = secrets.token_bytes(12)
        return base64.b64encode(nonce + AESGCM(self._key()).encrypt(nonce, value.encode(), purpose.encode())).decode()

    def open(self, sealed: str, purpose: str) -> str:
        try:
            raw = base64.b64decode(sealed, validate=True)
            return AESGCM(self._key()).decrypt(raw[:12], raw[12:], purpose.encode()).decode()
        except (InvalidTag, ValueError) as exc:
            raise Unreadable("this secret can't be read with this key") from exc
