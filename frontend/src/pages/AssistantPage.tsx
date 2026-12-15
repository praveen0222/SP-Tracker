import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { del, get } from "../api";
import AssistantPanel, { ActionCard, type PendingAction } from "../components/Assistant";
import { ago } from "../format";
import { ErrorBox, Loading } from "../components/ui";

/** Full-page assistant: history, pending changes, and the landing page for confirm links sent to MCP agents. */
export default function AssistantPage() {
  const [params, setParams] = useSearchParams();
  const actionId = params.get("action");
  const [sid, setSid] = useState<number | undefined>();
  const [key, setKey] = useState(0);
  const sessions = useQuery({ queryKey: ["chat-sessions", key], queryFn: () => get("/assistant/sessions") });
  const pending = useQuery({ queryKey: ["pending-actions", key], queryFn: () => get<PendingAction[]>("/assistant/actions") });
  const linked = useQuery({ queryKey: ["action", actionId], queryFn: () => get<PendingAction>(`/assistant/actions/${actionId}`), enabled: !!actionId });
  const status = useQuery({ queryKey: ["assistant-status"], queryFn: () => get("/assistant/status") });

  return (
    <>
      <div className="pagehead">
        <div>
          <h1>Assistant</h1>
          <p className="sub">Ask about your data or describe a change. You review and confirm every change.</p>
        </div>
        <div className="actions"><button className="btn" onClick={() => { setSid(undefined); setKey(key + 1); }}>New conversation</button></div>
      </div>
      {actionId && (
        <div className="card pad" style={{ marginBottom: 16 }}>
          <h3>Change requested by a connected agent</h3>
          {linked.isLoading ? <Loading /> : linked.error ? <ErrorBox error={linked.error} /> : linked.data && (
            <ActionCard action={linked.data} onChange={() => { void linked.refetch(); setParams({}); setKey(key + 1); }} />
          )}
        </div>
      )}
      <div className="split">
        <div className="card" style={{ height: "70vh", overflow: "hidden" }}>
          <AssistantPanel key={`${sid}-${key}`} sessionId={sid} page="/assistant" />
        </div>
        <div className="stack">
          {(pending.data ?? []).length > 0 && (
            <div className="card pad">
              <h3>Waiting for your confirmation</h3>
              {pending.data!.map((a) => <ActionCard key={a.id} action={a} onChange={() => void pending.refetch()} />)}
            </div>
          )}
          <div className="card">
            <div className="sec-h"><h3>Recent conversations</h3></div>
            <div className="list">
              {(sessions.data ?? []).length === 0 && <p className="empty">No conversations yet.</p>}
              {(sessions.data ?? []).map((s: any) => (
                <div key={s.id} className="item" onClick={() => setSid(s.id)}>
                  <div className="grow">{s.title}<div className="muted small">{ago(s.updated_at)}</div></div>
                  <button className="btn ghost sm" onClick={async (e) => { e.stopPropagation(); await del(`/assistant/sessions/${s.id}`); void sessions.refetch(); }}>Delete</button>
                </div>
              ))}
            </div>
          </div>
          <div className="card pad">
            <h3>What I can do for you</h3>
            <ul className="small" style={{ paddingLeft: 18 }}>
              {(status.data?.services ?? []).map((s: any) => (
                <li key={s.name}>{s.description}{s.changes_data && <span className="pill p-ai" style={{ marginLeft: 6 }}>needs confirmation</span>}</li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </>
  );
}
