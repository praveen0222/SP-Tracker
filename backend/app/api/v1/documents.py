"""Credential documents: upload (PDF, Word, Excel, PNG, JPEG), view-only page images, AI field suggestions."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, Path, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import require
from app.core.rbac import Actor
from app.core.timeutil import tz
from app.db.session import get_db
from app.domain.errors import DomainError, NotFound
from app.models import CredentialType, Document, Technician
from app.services import preview, storage
from app.services.audit import audit

router = APIRouter(tags=["documents"])
READ, WRITE = require("read"), require("ops.write")


def doc_out(d: Document) -> dict:
    return {"id": d.id, "filename": d.filename, "content_type": d.content_type, "size_bytes": d.size_bytes,
            "credential_type_id": d.credential_type_id, "uploaded_at": d.created_at.isoformat(),
            "extraction_status": d.extraction_status, "extraction": d.extraction}


def _doc(db: Session, did: int) -> Document:
    d = db.get(Document, did)
    if d is None:
        raise NotFound("Document", did)
    return d


@router.get("/technicians/{tid}/documents")
def list_documents(tid: int, actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(Document).where(Document.owner_type == "technician", Document.owner_id == tid)
                      .order_by(Document.created_at.desc()))
    return [doc_out(d) for d in rows]


@router.post("/technicians/{tid}/documents", status_code=201)
async def upload_document(tid: int, file: UploadFile = File(...), credential_type_id: int | None = Form(None),
                          extract: bool = Form(True), actor: Actor = Depends(WRITE),
                          db: Session = Depends(get_db)) -> dict:
    if db.get(Technician, tid) is None:
        raise NotFound("Technician", tid)
    if credential_type_id and db.get(CredentialType, credential_type_id) is None:
        raise NotFound("Credential type", credential_type_id)
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    ctype, ext = storage.validate_upload(file.filename or "", file.content_type or "", data)
    key = storage.new_key("technician", tid, ext)
    storage.get_storage().put(key, data, ctype)
    d = Document(owner_type="technician", owner_id=tid, filename=storage.safe_filename(file.filename or "document"),
                 content_type=ctype, size_bytes=len(data), storage_key=key, sha256=storage.sha256(data),
                 uploaded_by_id=actor.user.id, credential_type_id=credential_type_id)
    db.add(d)
    db.flush()
    audit(db, actor, "technician", tid, "document_uploaded", f"Uploaded {d.filename}")
    ai = get_settings().ai_configured
    if extract and ai:
        d.extraction_status = "queued"
    db.commit()
    if extract and ai:
        from app.worker.tasks import extract_document

        extract_document.delay(d.id, actor.user.id)
        db.refresh(d)
    return doc_out(d)


@router.get("/documents/{did}")
def get_document(did: int, actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    return doc_out(_doc(db, did))


def _viewer_label(actor: Actor) -> str:
    return f"{actor.user.email}  {datetime.now(tz()).strftime('%m/%d/%Y %I:%M %p')}  Confidential"


@router.get("/documents/{did}/view")
def view(did: int, actor: Actor = Depends(READ), db: Session = Depends(get_db)) -> dict:
    """View-only: says how many page images there are (or returns a sanitised HTML view). The original file is
    never sent to the browser, and there is deliberately no download route."""
    d = _doc(db, did)
    info = preview.describe(d, _viewer_label(actor))
    audit(db, actor, d.owner_type, d.owner_id, "document_viewed", f"Viewed {d.filename}")
    db.commit()
    return {**info, "filename": d.filename}


@router.get("/documents/{did}/view/pages/{page}")
def view_page(did: int, page: int = Path(ge=0, le=preview.MAX_PAGES - 1), actor: Actor = Depends(READ),
              db: Session = Depends(get_db)) -> Response:
    d = _doc(db, did)
    try:
        png = preview.render_page(d, page, _viewer_label(actor))
    except IndexError:
        raise NotFound("Page", page) from None
    return Response(png, media_type="image/png", headers={
        "Cache-Control": "no-store, private, max-age=0", "Content-Disposition": "inline",
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"})


@router.post("/documents/{did}/extract")
def extract(did: int, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> dict:
    d = _doc(db, did)
    if not get_settings().ai_configured:
        raise DomainError("ai_disabled", "AI is not configured for this environment.", 503)
    d.extraction_status = "queued"
    db.commit()
    from app.worker.tasks import extract_document

    extract_document.delay(d.id, actor.user.id)
    db.refresh(d)
    return doc_out(d)


@router.delete("/documents/{did}", status_code=204)
def delete_document(did: int, actor: Actor = Depends(WRITE), db: Session = Depends(get_db)) -> None:
    d = _doc(db, did)
    from app.models import TechnicianCredential

    for c in db.scalars(select(TechnicianCredential).where(TechnicianCredential.document_id == d.id)):
        c.document_id = None
    storage.get_storage().delete(d.storage_key)
    preview.forget(d)
    audit(db, actor, d.owner_type, d.owner_id, "document_deleted", f"Deleted {d.filename}")
    db.delete(d)
    db.commit()
