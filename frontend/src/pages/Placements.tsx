import { useState, type FormEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { get, post, qs } from "../api";
import { addDaysIso, money, todayIso, usDate, usDateTime } from "../format";
import { useLists, useSession } from "../session";
import { DayPicker, Days, DaysLeft, Drawer, Empty, ErrorBox, Field, Icon, Loading, Pager, Pill, StatusPill, useToast } from "../components/ui";

const NEXT: Record<string, string[]> = { Inbound: ["On Site", "Terminated"], "On Site": ["Outgoing", "Completed", "Terminated"], Outgoing: ["Completed", "Terminated"] };
export const STAGES = ["Due", "Asked Customer", "Customer approved", "Tech signed", "Customer declined"];

export default function Placements() {
  const { id } = useParams();
  const [sp, setSp] = useSearchParams();
  const nav = useNavigate();
  const { can } = useSession();
  const lists = useLists();
  const [offset, setOffset] = useState(0);
  const [limit, setLimit] = useState(25);
  const f = {
    status: sp.get("status") ?? "active", severity: sp.get("severity") ?? "", account_id: sp.get("account") ?? "",
    director_id: sp.get("director") ?? "", ends_within_days: sp.get("ends") ?? "", q: sp.get("q") ?? "",
  };
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); if (v) n.set(k, v); else n.delete(k); setSp(n); setOffset(0); };
  const accounts = useQuery({ queryKey: ["accounts", "all"], queryFn: () => get("/accounts?limit=200") });
  const list = useQuery({ queryKey: ["placements", f, limit, offset], queryFn: () => get(`/placements${qs({ ...f, limit, offset })}`) });

  return (
    <>
      <div className="pagehead">
        <div><h1>Placements</h1><p className="sub">Every contract, sorted by what ends first.</p></div>
        <div className="actions">{can("ops.write") && <button className="btn pri" onClick={() => set("new", "1")}><Icon name="plus" /> New placement</button>}</div>
      </div>
      <div className="toolbar">
        <div className="chips">
          {[["active", "Active"], ["Inbound", "Inbound"], ["On Site", "On site"], ["Outgoing", "Outgoing"], ["Completed", "Completed"], ["Terminated", "Terminated"]].map(([v, l]) => (
            <button key={v} className={`chip${f.status === v ? " on" : ""}`} onClick={() => set("status", v === "active" ? "" : v)}>{l}</button>
          ))}
        </div>
      </div>
      <div className="toolbar">
        <input className="input" placeholder="Search technician" value={f.q} onChange={(e) => set("q", e.target.value)} />
        <select className="input" value={f.severity} onChange={(e) => set("severity", e.target.value)} aria-label="Urgency">
          <option value="">Any urgency</option><option value="critical">Critical</option><option value="urgent">Urgent</option><option value="warning">Heads up</option><option value="past_end">Past end</option>
        </select>
        <select className="input" value={f.account_id} onChange={(e) => set("account", e.target.value)} aria-label="Account">
          <option value="">All accounts</option>{(accounts.data?.items ?? []).map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
        <select className="input" value={f.director_id} onChange={(e) => set("director", e.target.value)} aria-label="Director">
          <option value="">All directors</option>{lists.data?.directors.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
      </div>
      {list.error && <ErrorBox error={list.error} />}
      {list.isLoading ? <Loading /> : list.data && (
        <div className="card tablewrap">
          <table className="stack-t">
            <thead><tr><th>Technician</th><th>Account</th><th>Director</th><th>Shift</th><th>Days</th><th>Start</th><th>End</th><th>Left</th><th>Status</th><th>Renewal</th></tr></thead>
            <tbody>
              {list.data.items.map((p: any) => (
                <tr key={p.id} onClick={() => nav(`/placements/${p.id}${window.location.search}`)}>
                  <td>{p.technician.name}</td><td>{p.account.name}</td><td>{p.director?.name ?? "—"}</td><td>{p.shift?.label ?? "—"}</td>
                  <td><Days days={p.days} /></td><td>{usDate(p.start_date)}</td><td>{usDate(p.end_date)}</td>
                  <td>{["Completed", "Terminated"].includes(p.status) ? "—" : <DaysLeft days={p.days_left} severity={p.severity} />}</td>
                  <td><StatusPill s={p.status} /></td><td>{p.renewal_stage ? <Pill kind="p-info">{p.renewal_stage}</Pill> : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {list.data.items.length === 0 && <Empty>No placements match these filters.</Empty>}
          <Pager total={list.data.total} limit={limit} offset={offset} onChange={setOffset} onLimit={(n) => { setLimit(n); setOffset(0); }} />
        </div>
      )}
      {sp.get("new") && <NewPlacement technicianId={sp.get("technician")} requisitionId={sp.get("requisition")} onClose={() => set("new", "")} />}
      {id && <PlacementDrawer id={Number(id)} onClose={() => nav(`/placements${window.location.search}`)} />}
    </>
  );
}

function NewPlacement({ technicianId, requisitionId, onClose }: { technicianId: string | null; requisitionId: string | null; onClose: () => void }) {
  const lists = useLists();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const techs = useQuery({ queryKey: ["technicians", "unassigned"], queryFn: () => get("/technicians?placement=unassigned&limit=200") });
  const accounts = useQuery({ queryKey: ["accounts", "all"], queryFn: () => get("/accounts?limit=200") });
  const reqs = useQuery({ queryKey: ["requisitions", "Open"], queryFn: () => get("/requisitions?status=Open&limit=200") });
  const [f, setF] = useState<any>({ technician_id: technicianId ?? "", account_id: "", requisition_id: requisitionId ?? "", director_id: "", shift_id: "", days: ["Mon", "Tue", "Wed", "Thu", "Fri"], start_date: todayIso(), end_date: addDaysIso(91), employment_type: "Travel", comment: "" });
  const [err, setErr] = useState<unknown>(null);
  const up = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  async function submit(e: FormEvent) {
    e.preventDefault();
    setErr(null);
    const n = (v: string) => (v ? Number(v) : null);
    try {
      const p = await post("/placements", { ...f, technician_id: Number(f.technician_id), account_id: n(f.account_id), requisition_id: n(f.requisition_id), director_id: n(f.director_id), shift_id: n(f.shift_id), end_date: f.end_date || null, comment: f.comment || null });
      toast("Placement created");
      void qc.invalidateQueries();
      nav(`/placements/${p.id}`);
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <Drawer title="New placement" sub="Only technicians without an active placement can be chosen." onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn pri" form="newpl">Create placement</button></>}>
      <form id="newpl" className="form" onSubmit={submit}>
        <Field label="Technician" full>
          <select className="input" required value={f.technician_id} onChange={up("technician_id")}>
            <option value="">Choose a technician</option>{(techs.data?.items ?? []).map((t: any) => <option key={t.id} value={t.id}>{t.full_name} ({t.home_city ?? "—"}, {t.home_state ?? ""})</option>)}
          </select>
        </Field>
        <Field label="Requisition (optional)" full>
          <select className="input" value={f.requisition_id} onChange={up("requisition_id")}>
            <option value="">None</option>{(reqs.data?.items ?? []).map((r: any) => <option key={r.id} value={r.id}>#{r.id} · {r.account.name} · {r.req_type}</option>)}
          </select>
        </Field>
        {!f.requisition_id && (
          <Field label="Account" full>
            <select className="input" required value={f.account_id} onChange={up("account_id")}><option value="">Choose an account</option>{(accounts.data?.items ?? []).map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}</select>
          </Field>
        )}
        <Field label="Start date"><input className="input" type="date" required value={f.start_date} onChange={up("start_date")} /></Field>
        <Field label="End date"><input className="input" type="date" value={f.end_date} min={f.start_date} onChange={up("end_date")} /></Field>
        <Field label="Director"><select className="input" value={f.director_id} onChange={up("director_id")}><option value="">—</option>{lists.data?.directors.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
        <Field label="Shift"><select className="input" value={f.shift_id} onChange={up("shift_id")}><option value="">—</option>{lists.data?.shifts.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}</select></Field>
        <Field label="Employment"><select className="input" value={f.employment_type} onChange={up("employment_type")}><option>Travel</option><option>Local</option></select></Field>
        <Field label="Working days" full><DayPicker value={f.days} onChange={(days) => setF({ ...f, days })} /></Field>
        <Field label="Comment" full><textarea className="input" maxLength={500} value={f.comment} onChange={up("comment")} /></Field>
        <div className="full"><ErrorBox error={err} /></div>
      </form>
    </Drawer>
  );
}

export function PlacementDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const { can } = useSession();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const p = useQuery({ queryKey: ["placement", id], queryFn: () => get(`/placements/${id}`) });
  const [mode, setMode] = useState<null | "status" | "renewal" | "email">(null);
  const [err, setErr] = useState<unknown>(null);
  const done = (m: string) => { toast(m); setMode(null); setErr(null); void qc.invalidateQueries(); };
  if (p.isLoading) return <Drawer title="Placement" onClose={onClose}><Loading /></Drawer>;
  if (p.error) return <Drawer title="Placement" onClose={onClose}><ErrorBox error={p.error} /></Drawer>;
  const x = p.data;
  const active = ["Inbound", "On Site", "Outgoing"].includes(x.status);
  return (
    <Drawer wide title={x.technician.name} sub={<>{x.account.name} · <StatusPill s={x.status} /></>} onClose={onClose}
      footer={active ? (
        <>
          {can("ops.write") && <button className="btn" onClick={() => setMode("status")}>Change status</button>}
          {can("renewal.decide") && x.status !== "Inbound" && <button className="btn" onClick={() => setMode("renewal")}>Renewal</button>}
          {can("notify.send") && x.status !== "Inbound" && <button className="btn pri" onClick={() => setMode("email")}>Ask Customer to renew</button>}
        </>
      ) : undefined}>
      {x.needs_review && <div className="banner warn">The end date has passed. Extend it, or mark the placement completed.</div>}
      <div className="row" style={{ marginBottom: 12 }}>
        {active && <DaysLeft days={x.days_left} severity={x.severity} />}
        {x.renewal_stage && <Pill kind="p-info">Renewal: {x.renewal_stage}</Pill>}
      </div>
      <dl className="kv">
        <dt>Dates</dt><dd>{usDate(x.start_date)} – {usDate(x.end_date)}</dd>
        <dt>Director</dt><dd>{x.director?.name ?? "—"}</dd>
        <dt>Shift</dt><dd>{x.shift ? `${x.shift.label} (${x.shift.start_time}–${x.shift.end_time})` : "—"}</dd>
        <dt>Days</dt><dd><Days days={x.days} /></dd>
        <dt>Employment</dt><dd>{x.employment_type ?? "—"}</dd>
        {"pay_rate" in x && <><dt>Pay / bill rate</dt><dd>{money(x.pay_rate)} / {money(x.bill_rate)}</dd></>}
        {x.end_reason && <><dt>End reason</dt><dd>{x.end_reason}</dd></>}
        {x.comment && <><dt>Comment</dt><dd>{x.comment}</dd></>}
        {x.requisition_id && <><dt>Requisition</dt><dd><a href="#" onClick={(e) => { e.preventDefault(); nav(`/requisitions/${x.requisition_id}`); }}>#{x.requisition_id}</a></dd></>}
      </dl>
      <p style={{ marginTop: 12 }}><a href="#" onClick={(e) => { e.preventDefault(); nav(`/technicians/${x.technician.id}`); }}>Open technician profile</a></p>
      {mode === "status" && <StatusForm p={x} onDone={done} onError={setErr} />}
      {mode === "renewal" && <RenewalForm p={x} onDone={done} onError={setErr} />}
      {mode === "email" && <RenewalEmail p={x} onDone={done} onError={setErr} />}
      <ErrorBox error={err} />
      {can("ops.write") && ["Outgoing", "Terminated", "Completed"].includes(x.status) && (
        <button className="btn sm" style={{ marginTop: 12 }} onClick={async () => { try { const r = await post(`/placements/${x.id}/replacement`); done("Replacement requisition opened"); nav(`/requisitions/${r.requisition_id}`); } catch (e) { setErr(e); } }}>
          Open a replacement requisition
        </button>
      )}
      <div className="section-title">History</div>
      <div className="list card">
        {x.history.map((h: any, i: number) => (
          <div className="item" key={i} style={{ cursor: "default" }}>
            <div className="grow small">
              {h.to_status && h.to_status !== h.from_status && <>Status {h.from_status ?? "new"} → <b>{h.to_status}</b>. </>}
              {h.to_stage !== h.from_stage && <>Renewal {h.from_stage ?? "—"} → <b>{h.to_stage ?? "—"}</b>. </>}
              {h.reason && <span className="muted">{h.reason}</span>}
              <div className="muted">{h.actor} · {usDateTime(h.at)}</div>
            </div>
          </div>
        ))}
        {x.history.length === 0 && <Empty>No changes yet.</Empty>}
      </div>
    </Drawer>
  );
}

type FormProps = { p: any; onDone: (m: string) => void; onError: (e: unknown) => void };

function StatusForm({ p, onDone, onError }: FormProps) {
  const [to, setTo] = useState(NEXT[p.status]?.[0] ?? "");
  const [reason, setReason] = useState("");
  return (
    <div className="card pad stack" style={{ marginTop: 16 }}>
      <h3>Change status</h3>
      <div className="form">
        <Field label="New status"><select className="input" value={to} onChange={(e) => setTo(e.target.value)}>{(NEXT[p.status] ?? []).map((s) => <option key={s}>{s}</option>)}</select></Field>
        <Field label={to === "Terminated" ? "Reason (required)" : "Reason"}><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      </div>
      <div><button className="btn pri" onClick={() => post(`/placements/${p.id}/status`, { to_status: to, reason: reason || null }).then(() => onDone(`Status changed to ${to}`), onError)}>Save</button></div>
    </div>
  );
}

export function RenewalForm({ p, onDone, onError }: FormProps) {
  const [stage, setStage] = useState(p.renewal_stage ?? "Due");
  const [end, setEnd] = useState("");
  return (
    <div className="card pad stack" style={{ marginTop: 16 }}>
      <h3>Renewal</h3>
      <div className="steps">{STAGES.slice(0, 4).map((s) => <span key={s} className={s === stage ? "cur" : STAGES.indexOf(s) < STAGES.indexOf(stage) ? "done" : ""}>{s}</span>)}</div>
      <div className="form">
        <Field label="Stage"><select className="input" value={stage} onChange={(e) => setStage(e.target.value)}>{STAGES.map((s) => <option key={s}>{s}</option>)}</select></Field>
        {stage === "Tech signed" && <Field label="New end date" hint="The contract is extended to this date"><input className="input" type="date" required min={p.end_date ?? undefined} value={end} onChange={(e) => setEnd(e.target.value)} /></Field>}
      </div>
      {stage === "Customer declined" && <div className="banner warn small">The placement moves to Outgoing and ends on its current end date.</div>}
      <div><button className="btn pri" onClick={() => post(`/placements/${p.id}/renewal`, { stage, new_end_date: end || null }).then(() => onDone(`Renewal moved to ${stage}`), onError)}>Save</button></div>
    </div>
  );
}

function RenewalEmail({ p, onDone, onError }: FormProps) {
  const { config } = useSession();
  const draft = useQuery({ queryKey: ["renewal-draft", p.id], queryFn: () => get(`/placements/${p.id}/renewal-request`) });
  const [subject, setSubject] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  if (draft.isLoading) return <Loading />;
  if (draft.error) return <ErrorBox error={draft.error} />;
  const d = draft.data;
  return (
    <div className="card pad stack" style={{ marginTop: 16 }}>
      <h3>Ask the Customer to renew</h3>
      {!config.email_enabled && <div className="banner warn small">This environment has e-mail switched off (EMAIL_ENABLED=false). The message is saved, but not sent.</div>}
      <p className="small muted">To: {d.to.length ? d.to.join(", ") : "no renewal contact on this account"} {d.cc.length > 0 && `· Cc: ${d.cc.join(", ")}`}</p>
      <Field label="Subject"><input className="input" value={subject ?? d.subject} onChange={(e) => setSubject(e.target.value)} /></Field>
      <Field label="Message"><textarea className="input" rows={8} value={message ?? d.message} onChange={(e) => setMessage(e.target.value)} /></Field>
      <div><button className="btn pri" disabled={!d.to.length} onClick={() => post(`/placements/${p.id}/renewal-request`, { subject: subject ?? d.subject, message: message ?? d.message }).then((r) => onDone(r.email_enabled ? "Renewal request sent" : "Renewal request saved (e-mail is switched off)"), onError)}>Send</button></div>
    </div>
  );
}
