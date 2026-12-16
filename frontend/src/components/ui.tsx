import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError } from "../api";
import { DAY_NAMES, DAY_SHORT, SEVERITY, STATUS_PILL } from "../format";

/* ---------------- icons (same set as the wireframe) ---------------- */
const PATHS: Record<string, string> = {
  home: '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
  tech: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4-6 8-6s7 2 8 6"/>',
  place: '<rect x="3" y="4" width="18" height="17" rx="2"/><path d="M3 9h18M8 2v4M16 2v4"/>',
  renew: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
  acct: '<path d="M4 21V5a1 1 0 0 1 1-1h9v17M14 9h5a1 1 0 0 1 1 1v11M8 8h2M8 12h2M8 16h2"/>',
  req: '<path d="M9 4h6v3H9zM6 5H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1h-1M8 12h8M8 16h5"/>',
  rec: '<rect x="3" y="4" width="5" height="16" rx="1"/><rect x="10" y="4" width="5" height="10" rx="1"/><rect x="17" y="4" width="4" height="13" rx="1"/>',
  onb: '<path d="M9 12l2 2 4-4"/><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>',
  rdo: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  rep: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  adm: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
  menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  upload: '<path d="M12 16V4M7 9l5-5 5 5M4 20h16"/>',
  send: '<path d="M22 2 11 13M22 2l-7 20-4-9-9-4z"/>',
  out: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
};
export function Icon({ name, size = 18 }: { name: string; size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth={1.8}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" dangerouslySetInnerHTML={{ __html: PATHS[name] ?? "" }} />
  );
}

/* ---------------- pills ---------------- */
export const Pill = ({ children, kind = "" }: { children: ReactNode; kind?: string }) => <span className={`pill ${kind}`}>{children}</span>;
export const StatusPill = ({ s }: { s?: string | null }) => (s ? <Pill kind={STATUS_PILL[s] ?? ""}>{s}</Pill> : <span className="muted">—</span>);
export function DaysLeft({ days, severity }: { days: number | null; severity?: string | null }) {
  if (days == null) return <span className="muted">No end date</span>;
  if (days < 0) return <Pill kind="p-warn">{Math.abs(days)}d past end</Pill>;
  const s = severity ? SEVERITY[severity] : null;
  return <Pill kind={s ? s[1] : ""}>{days}d left</Pill>;
}
export function Days({ days }: { days: string[] }) {
  return (
    <span className="days" aria-label={days.join(", ")}>
      {DAY_NAMES.map((d) => <i key={d} className={days.includes(d) ? "on" : ""}>{DAY_SHORT[d]}</i>)}
    </span>
  );
}
export function DayPicker({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  return (
    <div className="toggle-days" role="group" aria-label="Working days">
      {DAY_NAMES.map((d) => (
        <button type="button" key={d} className={value.includes(d) ? "on" : ""} aria-pressed={value.includes(d)}
          onClick={() => onChange(value.includes(d) ? value.filter((x) => x !== d) : DAY_NAMES.filter((x) => x === d || value.includes(x)))}>
          {DAY_SHORT[d]}
        </button>
      ))}
    </div>
  );
}

/* ---------------- states ---------------- */
export const Loading = ({ label = "Loading…" }: { label?: string }) => <div className="loading"><span className="spinner" />{label}</div>;
export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof ApiError || error instanceof Error ? error.message : "Something went wrong.";
  return <div className="banner bad" role="alert">{msg}</div>;
}
export const Empty = ({ children }: { children: ReactNode }) => <div className="empty">{children}</div>;

/* ---------------- form field ---------------- */
export function Field({ label, hint, full, children }: { label: string; hint?: string; full?: boolean; children: ReactNode }) {
  return (
    <div className={`field${full ? " full" : ""}`}>
      <label>{label}</label>
      {children}
      {hint && <span className="hint">{hint}</span>}
    </div>
  );
}

/* ---------------- overlays ---------------- */
function useEscape(onClose: () => void) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
}
export function Drawer({ title, sub, onClose, children, footer, wide }: { title: ReactNode; sub?: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEscape(onClose);
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className={`drawer show${wide ? " wide" : ""}`} role="dialog" aria-modal="true" tabIndex={-1} ref={ref}>
        <div className="dh">
          <div style={{ flex: 1 }}>
            <h2>{title}</h2>
            {sub && <div className="muted small">{sub}</div>}
          </div>
          <button className="iconbtn" onClick={onClose} aria-label="Close"><Icon name="x" /></button>
        </div>
        <div className="db">{children}</div>
        {footer && <div className="df">{footer}</div>}
      </aside>
    </>
  );
}

/* ---------------- toast ---------------- */
const ToastCtx = createContext<(m: string) => void>(() => {});
export function ToastProvider({ children }: { children: ReactNode }) {
  const [msg, setMsg] = useState<string | null>(null);
  const t = useRef<number>(0);
  const show = useCallback((m: string) => {
    setMsg(m);
    window.clearTimeout(t.current);
    t.current = window.setTimeout(() => setMsg(null), 2800);
  }, []);
  return (
    <ToastCtx.Provider value={show}>
      {children}
      <div className={`toast${msg ? " show" : ""}`} role="status" aria-live="polite">{msg}</div>
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

/* ---------------- pager ---------------- */
export const PAGE_SIZES = [10, 25, 50];

/** Pagination footer: "Showing 1–10 of 40", rows per page, Previous, page numbers, Next. */
export function Pager({ total, limit, offset, onChange, onLimit, sizes = PAGE_SIZES, note }: {
  total: number; limit: number; offset: number; onChange: (o: number) => void;
  onLimit?: (n: number) => void; sizes?: number[]; note?: ReactNode;
}) {
  if (!total) return null;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.max(1, Math.ceil(total / limit));
  const lo = Math.max(1, Math.min(page - 2, pages - 4));
  const hi = Math.min(pages, lo + 4);
  const nums: number[] = []; // 0 marks a gap
  if (lo > 1) { nums.push(1); if (lo > 2) nums.push(0); }
  for (let i = lo; i <= hi; i++) nums.push(i);
  if (hi < pages) { if (hi < pages - 1) nums.push(0); nums.push(pages); }
  const goto = (p: number) => onChange((p - 1) * limit);
  return (
    <div className="pager">
      <span>Showing <b>{offset + 1}–{Math.min(offset + limit, total)}</b> of <b>{total}</b>{note ? <> {note}</> : null}</span>
      <div className="pg-ctl">
        {onLimit && (
          <label className="row" style={{ gap: 6 }}>Rows per page
            <select className="input" aria-label="Rows per page" value={limit} onChange={(e) => onLimit(Number(e.target.value))}>
              {sizes.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
        )}
        {pages > 1 && (
          <>
            <button className="btn sm" disabled={page === 1} onClick={() => goto(page - 1)}>Previous</button>
            {nums.map((n, i) => n === 0
              ? <span key={`gap${i}`} className="pg-gap">…</span>
              : <button key={n} className={`btn sm pg-n${n === page ? " on" : ""}`} aria-label={`Page ${n}`} aria-current={n === page ? "page" : undefined} onClick={() => goto(n)}>{n}</button>)}
            <button className="btn sm" disabled={page === pages} onClick={() => goto(page + 1)}>Next</button>
          </>
        )}
      </div>
    </div>
  );
}

/** Client-side paging for lists the API returns whole. The page resets when resetKey changes (a filter or search). */
export function usePaged<T>(items: T[] | undefined, size = 10, sizes: number[] = PAGE_SIZES, resetKey?: unknown) {
  const [limit, setLimit] = useState(size);
  const [offset, setOffset] = useState(0);
  useEffect(() => { setOffset(0); }, [resetKey]);
  const all = items ?? [];
  const total = all.length;
  const safe = offset >= total ? Math.max(0, Math.floor((total - 1) / limit) * limit) : offset;
  const rows = all.slice(safe, safe + limit);
  const pager = <Pager total={total} limit={limit} offset={safe} onChange={setOffset} onLimit={(n) => { setLimit(n); setOffset(0); }} sizes={sizes} />;
  return { rows, pager };
}
