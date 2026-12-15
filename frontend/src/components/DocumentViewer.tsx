import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { get, imageUrl } from "../api";
import { ErrorBox, Loading } from "./ui";

interface ViewInfo {
  kind: "pages" | "html" | "unavailable";
  filename: string;
  pages?: number;
  total_pages?: number;
  html?: string;
  message?: string;
}

/** View-only document viewer. The server never sends the original file: it sends page images stamped with
 * the viewer's e-mail and the time. This viewer has no download or print, and blocks save/print/copy
 * shortcuts and the right-click menu while it is open. (No web page can stop a screenshot; the watermark
 * shows who took it, and every view is recorded in the audit log.) */
export default function DocumentViewer({ docId, filename, onClose }: { docId: number; filename: string; onClose: () => void }) {
  const [info, setInfo] = useState<ViewInfo | null>(null);
  const [pages, setPages] = useState<string[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [zoom, setZoom] = useState(1);
  const urls = useRef<string[]>([]);

  useEffect(() => {
    let alive = true;
    get<ViewInfo>(`/documents/${docId}/view`)
      .then(async (v) => {
        if (!alive) return;
        setInfo(v);
        for (let i = 0; i < (v.kind === "pages" ? v.pages ?? 0 : 0); i++) {
          const u = await imageUrl(`/documents/${docId}/view/pages/${i}`);
          if (!alive) return URL.revokeObjectURL(u);
          urls.current.push(u);
          setPages([...urls.current]);
        }
      })
      .catch((e) => alive && setErr(e));
    return () => {
      alive = false;
      urls.current.forEach((u) => URL.revokeObjectURL(u));
      urls.current = [];
    };
  }, [docId]);

  useEffect(() => {
    document.body.classList.add("viewing-doc");
    const keys = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase();
      if (e.key === "Escape") onClose();
      else if ((e.ctrlKey || e.metaKey) && ["s", "p", "c", "a"].includes(k)) e.preventDefault();
      else if ((e.ctrlKey || e.metaKey) && (k === "=" || k === "+")) { e.preventDefault(); setZoom((z) => Math.min(2.5, z + 0.25)); }
      else if ((e.ctrlKey || e.metaKey) && k === "-") { e.preventDefault(); setZoom((z) => Math.max(0.5, z - 0.25)); }
    };
    const block = (e: Event) => e.preventDefault();
    window.addEventListener("keydown", keys, true);
    window.addEventListener("beforeprint", block);
    return () => {
      document.body.classList.remove("viewing-doc");
      window.removeEventListener("keydown", keys, true);
      window.removeEventListener("beforeprint", block);
    };
  }, [onClose]);

  const stop = (e: React.SyntheticEvent) => e.preventDefault();
  const more = info?.kind === "pages" && (info.total_pages ?? 0) > (info.pages ?? 0);

  // Rendered at <body> level so no transformed parent (drawers animate with transform) can trap it.
  return createPortal(
    <div className="viewer" role="dialog" aria-modal="true" aria-label={`Viewing ${filename}`} onContextMenu={stop} onDragStart={stop} onCopy={stop}>
      <div className="viewer-bar">
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="viewer-title">{filename}</div>
          <div className="small viewer-sub">View only{info?.kind === "pages" ? ` · ${info.total_pages} page${info.total_pages === 1 ? "" : "s"}` : ""} · downloading and printing are turned off</div>
        </div>
        {info?.kind === "pages" && (
          <div className="row" style={{ gap: 6 }}>
            <button className="btn sm" onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))} aria-label="Zoom out">−</button>
            <span className="small" style={{ minWidth: 44, textAlign: "center" }}>{Math.round(zoom * 100)}%</span>
            <button className="btn sm" onClick={() => setZoom((z) => Math.min(2.5, z + 0.25))} aria-label="Zoom in">+</button>
          </div>
        )}
        <button className="btn sm" onClick={onClose}>Close</button>
      </div>
      <div className="viewer-body">
        {err ? <div className="viewer-msg"><ErrorBox error={err} /></div> : !info ? <Loading label="Preparing pages…" /> : null}
        {info?.kind === "unavailable" && <div className="viewer-msg banner warn">{info.message}</div>}
        {info?.kind === "html" && (
          // No scripts can run in this frame (empty sandbox), and the server already removed any.
          <iframe className="viewer-html" title={filename} sandbox="" srcDoc={info.html} style={{ width: `${Math.min(100, 70 * zoom)}%` }} />
        )}
        {info?.kind === "pages" && (
          <div className="viewer-pages">
            {pages.map((u, i) => (
              <div key={i} className="viewer-page" style={{ width: `min(${Math.round(900 * zoom)}px, 100%)` }}>
                <img src={u} alt={`Page ${i + 1} of ${filename}`} draggable={false} />
                <div className="viewer-shield" aria-hidden="true" />
              </div>
            ))}
            {pages.length < (info.pages ?? 0) && <Loading label={`Loading page ${pages.length + 1} of ${info.pages}…`} />}
            {more && pages.length === info.pages && <div className="small viewer-sub">Showing the first {info.pages} of {info.total_pages} pages.</div>}
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}
