"""Storage layer for credential documents: local disk (dev) or Azure Blob Storage (Azure).
Files are never served directly; the API streams them after a permission check."""
from __future__ import annotations

import hashlib
import os
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings
from app.domain.errors import DomainError

ALLOWED = {
    "application/pdf": (b"%PDF-", ".pdf"),
    "image/png": (b"\x89PNG\r\n\x1a\n", ".png"),
    "image/jpeg": (b"\xff\xd8\xff", ".jpg"),
}


class Storage(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise DomainError("bad_key", "Invalid storage key", 400)
        return p

    def put(self, key: str, data: bytes, content_type: str) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class AzureBlobStorage:
    def __init__(self) -> None:
        from azure.storage.blob import BlobServiceClient

        s = get_settings()
        if s.azure_storage_connection_string:
            svc = BlobServiceClient.from_connection_string(s.azure_storage_connection_string)
        else:
            from azure.identity import DefaultAzureCredential

            svc = BlobServiceClient(s.azure_storage_account_url,
                                    credential=DefaultAzureCredential(managed_identity_client_id=s.azure_client_id or None))
        self.container = svc.get_container_client(s.azure_storage_container)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        from azure.storage.blob import ContentSettings

        self.container.upload_blob(key, data, overwrite=False, content_settings=ContentSettings(content_type=content_type))

    def get(self, key: str) -> bytes:
        return self.container.download_blob(key).readall()

    def delete(self, key: str) -> None:
        self.container.delete_blob(key, delete_snapshots="include")


@lru_cache
def get_storage() -> Storage:
    s = get_settings()
    return AzureBlobStorage() if s.storage_backend == "azure_blob" else LocalStorage(s.local_storage_dir)


def validate_upload(filename: str, content_type: str, data: bytes) -> tuple[str, str]:
    """Returns (content_type, extension). Checks size and the real file signature, not just the header."""
    s = get_settings()
    if len(data) == 0:
        raise DomainError("empty_file", "The file is empty.", 422)
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise DomainError("file_too_large", f"Files must be {s.max_upload_mb} MB or smaller.", 413)
    for ctype, (magic, ext) in ALLOWED.items():
        if data.startswith(magic):
            return ctype, ext
    raise DomainError("unsupported_file", "Upload a PDF, PNG or JPEG file.", 415)


def new_key(owner_type: str, owner_id: int, ext: str) -> str:
    return f"{owner_type}/{owner_id}/{uuid.uuid4().hex}{ext}"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_filename(name: str) -> str:
    base = os.path.basename(name or "document")
    return "".join(ch for ch in base if ch.isalnum() or ch in "._- ")[:200] or "document"
