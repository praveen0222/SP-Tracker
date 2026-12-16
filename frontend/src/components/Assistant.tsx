import { useEffect, useRef, useState, type MouseEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import DOMPurify from "dompurify";
import { get, post } from "../api";
import { usDateTime } from "../format";
import { useSession } from "../session";
import { ErrorBox, Icon } from "./ui";

export interface PendingAction {
  id: number;
  tool: string;
  summary: string;
  status: "pending" | "done" | "cancelled" | "expired" | "failed";
  result?: Record<string, any> | null;
  expires_at: string;
}
interface Msg {
  id: number | string;
  role: "user" | "assistant";
  text?: string | null;
  html?: string | null;
  actions?: PendingAction[];
  blocked?: boolean;
}

// Second layer of defence after the server-side allow-list: only formatting tags, only in-app links.
const PURIFY = {
  ALLOWED_TAGS: ["p", "br", "b", "strong", "i", "em", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td",
    "h3", "h4", "span", "div", "a", "code", "small", "hr", "blockquote"],
  ALLOWED_ATTR: ["href", "class", "colspan", "title"],
  ALLOWED_URI_REGEXP: /^\/(?!\/)/,
};
export const cleanHtml = (h: string) => DOMPurify.sanitize(h, PURIFY);

export function ActionCard({ action, onChange }: { action: PendingAction; onChange: (a: PendingAction) => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const qc = useQueryClient();
  async function act(kind: "confirm" | "cancel") {
    setBusy(true);
    setErr(null);
    try {
      const a = await post<PendingAction>(`/assistant/actions/${action.id}/${kind}`);
      onChange(a);
      if (a.status === "done") void qc.invalidateQueries();
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }
  const label: Record<string, string> = { done: "Done", cancelled: "Cancelled", expired: "Expired", failed: "Couldn't complete" };
  return (
    <div className="action-card" role="group" aria-label="Change waiting for confirmation">
      <div className="small muted">Change prepared by the assistant</div>
      <div style={{ fontWeight: 600 }}>{action.summary}</div>
      {action.status === "pending" ? (
        <div className="row">
          <button className="btn pri sm" disabled={busy} onClick={() => act("confirm")}>Confirm</button>
          <button className="btn sm" disabled={busy} onClick={() => act("cancel")}>Cancel</button>
          <span className="muted small">Expires {usDateTime(action.expires_at)}</span>
        </div>
      ) : (
        <div className="row small">
          <span className={`pill ${action.status === "done" ? "p-ok" : action.status === "failed" ? "p-bad" : ""}`}>{label[action.status]}</span>
          {action.status === "failed" && <span className="err">{action.result?.error}</span>}
        </div>
      )}
      <ErrorBox error={err} />
    </div>
  );
}

const SUGGESTIONS: Record<string, string[]> = {
  default: ["Who ends in the next 30 days?", "Which renewals are waiting on the Customer?", "Show open requisitions and best matches"],
  director: ["Which of my contracts end this month?", "Renewals waiting on a decision", "Past-end placements to review"],
  recruiter: ["Best matches for the newest requisition", "New hires with checks still pending", "Add a technician and link them to a requisition"],
};

export default function AssistantPanel({ page, sessionId: initial }: { page?: string; sessionId?: number }) {
  const { me } = useSession();
  const [sessionId, setSessionId] = useState<number | undefined>(initial);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const end = useRef<HTMLDivElement>(null);
  const nav = useNavigate();

  useEffect(() => {
    if (!initial) return;
    get(`/assistant/sessions/${initial}`).then((s) => setMsgs(s.messages)).catch(setErr);
  }, [initial]);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth" });
  }, [msgs, busy]);

  async function send(t: string) {
    const q = t.trim();
    if (!q || busy) return;
    setText("");
    setErr(null);
    setMsgs((m) => [...m, { id: `u${Date.now()}`, role: "user", text: q }]);
    setBusy(true);
    try {
      const r = await post("/assistant/messages", { text: q, session_id: sessionId, page });
      setSessionId(r.session_id);
      setMsgs((m) => [...m, r.message]);
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  // In-app links inside answers navigate without reloading the page.
  function onClick(e: MouseEvent<HTMLDivElement>) {
    const a = (e.target as HTMLElement).closest("a");
    const href = a?.getAttribute("href");
    if (href?.startsWith("/")) {
      e.preventDefault();
      nav(href);
    }
  }

  const tips = SUGGESTIONS[me.role] ?? SUGGESTIONS.default;
  return (
    <div className="chat">
      <div className="msgs" onClick={onClick}>
        {msgs.length === 0 && (
          <div className="bubble">
            <p>Hi {me.name.split(" ")[0]}, I can look things up and prepare changes for you: adding technicians, placing them on requisitions, moving renewals, logging days off, nudging new hires and more.</p>
            <p className="muted small">I always show you a change before it happens. Nothing is saved until you confirm.</p>
          </div>
        )}
        {msgs.map((m) =>
          m.role === "user" ? (
            <div key={m.id} className="me">{m.text}</div>
          ) : (
            <div key={m.id} className="bot">
              <div className={`bubble${m.blocked ? " blocked" : ""}`} dangerouslySetInnerHTML={{ __html: cleanHtml(m.html ?? "") }} />
              {(m.actions ?? []).map((a) => (
                <ActionCard key={a.id} action={a} onChange={(na) => setMsgs((all) => all.map((x) => (x.id === m.id ? { ...x, actions: x.actions?.map((y) => (y.id === na.id ? na : y)) } : x)))} />
              ))}
            </div>
          ),
        )}
        {busy && <div className="bot"><div className="bubble"><span className="spinner" /> Working on it…</div></div>}
        <ErrorBox error={err} />
        <div ref={end} />
      </div>
      {msgs.length === 0 && (
        <div className="suggest">{tips.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}</div>
      )}
      <form className="compose" onSubmit={(e) => { e.preventDefault(); void send(text); }}>
        <textarea className="input" value={text} maxLength={4000} placeholder="Ask a question or describe a change…" aria-label="Message"
          onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(text); } }} />
        <button className="btn pri" disabled={busy || !text.trim()} aria-label="Send"><Icon name="send" /></button>
      </form>
    </div>
  );
}
