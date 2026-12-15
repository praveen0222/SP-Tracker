"""Storage layer for credential documents: local disk (dev) or Azure Blob Storage (Azure).
Files are never served directly; the API streams them after a permission check."""
from __future__ import annotations

import hashlib
import io
import os
import threading
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings
from app.domain.errors import DomainError

PDF, PNG, JPEG = "application/pdf", "image/png", "image/jpeg"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOC, XLS = "application/msword", "application/vnd.ms-excel"
OFFICE = {DOCX, XLSX, DOC, XLS}
EXT = {PDF: ".pdf", PNG: ".png", JPEG: ".jpg", DOCX: ".docx", XLSX: ".xlsx", DOC: ".doc", XLS: ".xls"}
PDFIUM_LOCK = threading.Lock()  # PDFium (PDF rendering) is not thread-safe
ACCEPTED_LABEL = "PDF, Word (.doc, .docx), Excel (.xls, .xlsx), PNG or JPEG"

_ZIP, _OLE = b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MAX_UNZIPPED = 150 * 1024 * 1024  # zip-bomb guard for .docx/.xlsx
_MAX_ENTRIES = 3000


def _reject(msg: str) -> DomainError:
    return DomainError("unsupported_file", msg, 415)


def _sniff_ooxml(data: bytes) -> str:
    """.docx / .xlsx are ZIP packages: check what is inside, refuse macros, encryption and zip bombs."""
    import zipfile

    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except zipfile.BadZipFile as exc:
        raise _reject("The file is damaged or not a real Word/Excel file.") from exc
    if len(infos) > _MAX_ENTRIES or sum(i.file_size for i in infos) > _MAX_UNZIPPED:
        raise _reject("The file is too complex to accept.")
    if any(i.flag_bits & 0x1 for i in infos):
        raise _reject("Password-protected files can't be viewed. Upload an unprotected copy.")
    names = {i.filename for i in infos}
    if "[Content_Types].xml" not in names:
        raise _reject("The file is not a real Word or Excel document.")
    types = z.read("[Content_Types].xml")[:200_000].lower()
    if any(n.lower().endswith("vbaproject.bin") for n in names) or b"macroenabled" in types:
        raise _reject("Macro-enabled files (.docm, .xlsm) are not accepted. Save as .docx or .xlsx.")
    if "word/document.xml" in names:
        return DOCX
    if "xl/workbook.xml" in names:
        return XLSX
    raise _reject("Only Word and Excel documents are accepted (not PowerPoint or other packages).")


def _sniff_ole(data: bytes) -> str:
    """Legacy .doc / .xls: check the streams; refuse macros and encryption."""
    import olefile

    try:
        ole = olefile.OleFileIO(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise _reject("The file is damaged or not a real Word/Excel file.") from exc
    try:
        streams = {"/".join(e).lower() for e in ole.listdir(streams=True, storages=True)}
        if {"encryptioninfo", "encryptedpackage"} & streams:
            raise _reject("Password-protected files can't be viewed. Upload an unprotected copy.")
        if any(s.startswith(("macros", "_vba_project_cur")) or "/vba" in s for s in streams):
            raise _reject("Files with macros are not accepted. Save without macros and upload again.")
        if "worddocument" in streams:
            return DOC
        if "workbook" in streams or "book" in streams:
            return XLS
    finally:
        ole.close()
    raise _reject("Only Word and Excel documents are accepted.")


def _check_pdf(data: bytes) -> None:
    import pypdfium2 as pdfium

    with PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            if "password" in str(exc).lower():
                raise _reject("Password-protected PDFs can't be viewed. Upload an unlocked copy.") from exc
            raise _reject("The PDF is damaged and can't be opened.") from exc
        try:
            if len(pdf) == 0:
                raise _reject("The PDF has no pages.")
        finally:
            pdf.close()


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
    """Returns (content_type, extension). Decides from the file's real contents, never its name or the
    browser's claim, and refuses macros, encryption and zip bombs."""
    s = get_settings()
    if len(data) == 0:
        raise DomainError("empty_file", "The file is empty.", 422)
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise DomainError("file_too_large", f"Files must be {s.max_upload_mb} MB or smaller.", 413)
    if data.startswith(b"%PDF-"):
        _check_pdf(data)
        ctype = PDF
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        ctype = PNG
    elif data.startswith(b"\xff\xd8\xff"):
        ctype = JPEG
    elif data.startswith(_ZIP):
        ctype = _sniff_ooxml(data)
    elif data.startswith(_OLE):
        ctype = _sniff_ole(data)
    else:
        raise _reject(f"Upload a {ACCEPTED_LABEL} file.")
    return ctype, EXT[ctype]


def new_key(owner_type: str, owner_id: int, ext: str) -> str:
    return f"{owner_type}/{owner_id}/{uuid.uuid4().hex}{ext}"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_filename(name: str) -> str:
    base = os.path.basename(name or "document")
    return "".join(ch for ch in base if ch.isalnum() or ch in "._- ")[:200] or "document"
