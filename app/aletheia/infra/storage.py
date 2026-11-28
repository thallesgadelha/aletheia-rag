"""Content-addressed storage for original uploads.

Originals are kept so a document can be re-processed (new chunking strategy, new parser) without
asking anyone to upload it again. Keys are ``<tenant>/<sha256[:2]>/<sha256>``: identical bytes are
stored once per tenant, and a key can never point at different content.
"""

import asyncio
import hashlib
import os
import tempfile
import uuid
from pathlib import Path
from typing import Protocol


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def blob_key(tenant_id: uuid.UUID, content_hash: str) -> str:
    return f"{tenant_id}/{content_hash[:2]}/{content_hash}"


class BlobNotFoundError(KeyError):
    pass


class BlobStore(Protocol):
    async def put(self, tenant_id: uuid.UUID, data: bytes) -> str: ...

    async def get(self, key: str) -> bytes: ...


class LocalBlobStore:
    """Filesystem implementation (a Docker volume in compose). S3/MinIO can replace it later."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root):  # keys are derived, but never trust a path
            raise ValueError("blob key escapes the storage root")
        return path

    async def put(self, tenant_id: uuid.UUID, data: bytes) -> str:
        key = blob_key(tenant_id, sha256_hex(data))
        await asyncio.to_thread(self._write_once, self._path(key), data)
        return key

    async def get(self, key: str) -> bytes:
        path = self._path(key)
        try:
            return await asyncio.to_thread(path.read_bytes)
        except FileNotFoundError as exc:
            raise BlobNotFoundError(key) from exc

    @staticmethod
    def _write_once(path: Path, data: bytes) -> None:
        if path.exists():
            return  # content-addressed: same key, same bytes
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temp file and rename: readers never see a half-written blob.
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
