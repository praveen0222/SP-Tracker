"""View-only document viewer.

The original file NEVER leaves the server. People see page images that are rendered here and stamped with
their own e-mail and the time, so there is no file to download and any screenshot shows who took it.

* PDF: each page is rendered with PDFium.
* PNG/JPEG: re-drawn (strips metadata and anything hidden in the file).
* Word/Excel: turned into a PDF once with LibreOffice (installed in the Docker image), cached next to the
  original in storage, then rendered like a PDF. Where LibreOffice isn't installed (a developer laptop),
  .docx/.xlsx/.xls fall back to a plain, sanitised HTML view; legacy .doc then can't be previewed.
"""
from __future__ import annotations

import html
import io
import logging
import os
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import nh3

from app.core.config import get_settings
from app.models import Document
from app.services import storage
from app.services.storage import DOC, DOCX, JPEG, OFFICE, PDF, PNG, XLS, XLSX

log = logging.getLogger(__name__)
MAX_PAGES = 30
MAX_WIDTH_PX = 1600
_PDFIUM = storage.PDFIUM_LOCK  # PDFium is not thread-safe


# ------------------------------------------------------------------ office -> PDF
def converter() -> str | None:
    s = get_settings()
    if s.office_converter_path:
        return s.office_converter_path if Path(s.office_converter_path).exists() else None
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    win = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LibreOffice" / "program" / "soffice.exe"
    return str(win) if win.exists() else None


def _convert_to_pdf(raw: bytes, ext: str) -> bytes | None:
    exe = converter()
    if not exe:
        return None
    with tempfile.TemporaryDirectory(prefix="spt-view-") as d:
        src = Path(d) / f"input{ext}"
        src.write_bytes(raw)
        profile = (Path(d) / "profile").as_uri()  # private profile: parallel conversions don't collide
        try:
            subprocess.run([exe, f"-env:UserInstallation={profile}", "--headless", "--norestore", "--nolockcheck",
                            "--nodefault", "--convert-to", "pdf", "--outdir", d, str(src)],
                           capture_output=True, timeout=120, check=False)
        except subprocess.TimeoutExpired:
            log.warning("Office conversion timed out")
            return None
        out = Path(d) / "input.pdf"
        return out.read_bytes() if out.exists() else None


def _view_key(doc: Document) -> str:
    return f"{doc.storage_key}.view.pdf"


def _get_or_none(key: str) -> bytes | None:
    try:
        return storage.get_storage().get(key)
    except Exception:  # noqa: BLE001  (missing blob/file)
        return None


@lru_cache(maxsize=8)
def _pdf_for(storage_key: str, content_type: str) -> bytes | None:
    """The PDF to render for a document (the original PDF, or the cached conversion of a Word/Excel file)."""
    if content_type == PDF:
        return storage.get_storage().get(storage_key)
    if content_type not in OFFICE:
        return None
    view_key = f"{storage_key}.view.pdf"
    cached = _get_or_none(view_key)
    if cached:
        return cached
    pdf = _convert_to_pdf(storage.get_storage().get(storage_key), storage.EXT[content_type])
    if pdf:
        try:
            storage.get_storage().put(view_key, pdf, PDF)
        except Exception:  # noqa: BLE001  (another request stored it first)
            pass
    return pdf


def forget(doc: Document) -> None:
    """Called when a document is deleted."""
    _pdf_for.cache_clear()
    try:
        storage.get_storage().delete(_view_key(doc))
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ describe / render
def describe(doc: Document, label: str) -> dict:
    if doc.content_type in (PNG, JPEG):
        return {"kind": "pages", "pages": 1, "total_pages": 1}
    pdf = _pdf_for(doc.storage_key, doc.content_type)
    if pdf:
        import pypdfium2 as pdfium

        with _PDFIUM:
            p = pdfium.PdfDocument(pdf)
            n = len(p)
            p.close()
        return {"kind": "pages", "pages": min(n, MAX_PAGES), "total_pages": n}
    if doc.content_type in (DOCX, XLSX, XLS):
        raw = storage.get_storage().get(doc.storage_key)
        return {"kind": "html", "html": office_html(raw, doc.content_type, label)}
    return {"kind": "unavailable",
            "message": "This old-format Word file (.doc) can't be previewed on this server. It can be viewed "
                       "once LibreOffice is installed (it is in the Azure deployment)."}


def render_page(doc: Document, page: int, label: str) -> bytes:
    from PIL import Image, ImageOps

    if doc.content_type in (PNG, JPEG):
        if page != 0:
            raise IndexError(page)
        with Image.open(io.BytesIO(storage.get_storage().get(doc.storage_key))) as im:
            img = ImageOps.exif_transpose(im).convert("RGB")
        img.thumbnail((MAX_WIDTH_PX, MAX_WIDTH_PX * 2))
    else:
        pdf = _pdf_for(doc.storage_key, doc.content_type)
        if not pdf or page >= MAX_PAGES:
            raise IndexError(page)
        import pypdfium2 as pdfium

        with _PDFIUM:
            p = pdfium.PdfDocument(pdf)
            try:
                if page >= len(p):
                    raise IndexError(page)
                pg = p[page]
                scale = min(2.0, MAX_WIDTH_PX / max(pg.get_width(), 1))
                img = pg.render(scale=scale, may_draw_forms=True).to_pil().convert("RGB")
                pg.close()
            finally:
                p.close()
    img = watermark(img, label)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def watermark(img, label: str):  # noqa: ANN001, ANN201
    """Repeats the viewer's e-mail and the time diagonally across the page, lightly."""
    from PIL import Image, ImageDraw, ImageFont

    w, h = img.size
    size = max(14, w // 55)
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        font = ImageFont.load_default()
    diag = int((w ** 2 + h ** 2) ** 0.5)
    layer = Image.new("RGBA", (diag, diag), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    text = f"{label}   ·   "
    tw = max(int(draw.textlength(text, font=font)), 1)
    for row, y in enumerate(range(0, diag, size * 7)):
        for x in range(-(row % 2) * tw // 2, diag, tw):
            draw.text((x, y), text, font=font, fill=(90, 99, 95, 52))
    layer = layer.rotate(30, resample=Image.BICUBIC)
    left, top = (diag - w) // 2, (diag - h) // 2
    base = img.convert("RGBA")
    base.alpha_composite(layer.crop((left, top, left + w, top + h)))
    return base.convert("RGB")


# ------------------------------------------------------------------ fallback HTML (no LibreOffice)
_TAGS = {"p", "br", "b", "strong", "i", "em", "u", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td",
         "h1", "h2", "h3", "h4", "h5", "h6", "span", "div", "caption"}


def office_html(raw: bytes, ctype: str, label: str) -> str:
    if ctype == DOCX:
        import mammoth

        body = mammoth.convert_to_html(io.BytesIO(raw), convert_image=lambda _img: {}).value
    else:
        body = "".join(f"<h3>{html.escape(name)}</h3>{_table(rows)}" for name, rows in _sheets(raw, ctype))
    clean = nh3.clean(body, tags=_TAGS, attributes={"td": {"colspan", "rowspan"}, "th": {"colspan", "rowspan"}},
                      url_schemes=set(), link_rel=None)
    mark = html.escape(label)
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' width='420' height='220'><text x='10' y='120' "
           "transform='rotate(-30 210 110)' fill='rgba(90,99,95,0.18)' font-family='Arial' font-size='15'>"
           f"{mark}</text></svg>")
    from urllib.parse import quote

    style = ("body{font:14px/1.5 Arial,sans-serif;color:#000000;margin:24px;-webkit-user-select:none;user-select:none;"
             f"background-image:url(\"data:image/svg+xml,{quote(svg)}\")}}"
             "table{border-collapse:collapse;margin:8px 0 20px;font-size:13px}td,th{border:1px solid #d0d5dd;"
             "padding:4px 8px;vertical-align:top}h3{margin:18px 0 6px;color:#000000;border-left:4px solid #6390c6;padding-left:8px}"
             "@media print{body{display:none}}")
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{style}</style></head><body>{clean}</body></html>"


def _sheets(raw: bytes, ctype: str, max_sheets: int = 10, max_rows: int = 500, max_cols: int = 40):  # noqa: ANN202
    if ctype == XLSX:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        try:
            for ws in wb.worksheets[:max_sheets]:
                rows = [["" if v is None else str(v) for v in r[:max_cols]]
                        for r in ws.iter_rows(max_row=max_rows, values_only=True)]
                yield ws.title, rows
        finally:
            wb.close()
    else:
        import xlrd

        wb = xlrd.open_workbook(file_contents=raw, on_demand=True)
        for i in range(min(wb.nsheets, max_sheets)):
            ws = wb.sheet_by_index(i)
            yield ws.name, [[str(c.value) if c.value not in (None, "") else "" for c in ws.row(r)[:max_cols]]
                            for r in range(min(ws.nrows, max_rows))]


def _table(rows: list[list[str]]) -> str:
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return "<p><i>(empty sheet)</i></p>"
    return "<table>" + "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in rows) + "</table>"


# ------------------------------------------------------------------ text for the AI reader
def document_text(doc: Document, raw: bytes, limit: int = 12000) -> str:
    if doc.content_type == PDF:
        from pypdf import PdfReader

        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages[:5])[:limit]
    if doc.content_type == DOCX:
        import mammoth

        return mammoth.extract_raw_text(io.BytesIO(raw)).value[:limit]
    if doc.content_type in (XLSX, XLS):
        return "\n".join(f"[{name}]\n" + "\n".join(" | ".join(c for c in r if c) for r in rows if any(r))
                         for name, rows in _sheets(raw, doc.content_type, max_rows=200))[:limit]
    if doc.content_type == DOC:
        pdf = _pdf_for(doc.storage_key, doc.content_type)
        if pdf:
            from pypdf import PdfReader

            return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(pdf)).pages[:5])[:limit]
    return ""


def first_page_png(doc: Document) -> bytes | None:
    """For scanned PDFs (no text layer): page 1 as an image for the AI reader. No watermark."""
    pdf = _pdf_for(doc.storage_key, doc.content_type)
    if not pdf:
        return None
    import pypdfium2 as pdfium

    with _PDFIUM:
        p = pdfium.PdfDocument(pdf)
        try:
            pg = p[0]
            img = pg.render(scale=min(2.0, MAX_WIDTH_PX / max(pg.get_width(), 1))).to_pil().convert("RGB")
            pg.close()
        finally:
            p.close()
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()
