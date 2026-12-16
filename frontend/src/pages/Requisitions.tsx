import { useState, type FormEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { get, patch, post, qs } from "../api";
import { money, usDate } from "../format";
import { useLists, useSession } from "../session";
import { DayPicker, Days, Drawer, Empty, ErrorBox, Field, Icon, Loading, Pill, StatusPill, usePaged, useToast } from "../components/ui";

export default function Requisitions() {
  const { id } = useParams();
  const [sp, setSp] = useSearchParams();
  const nav = useNavigate();
  const { can } = useSession();
  const status = sp.get("status") ?? "Open";
  const list = useQuery({ queryKey: ["requisitions", status], queryFn: () => get(`/requisitions${qs({ status, limit: 200 })}`) });
  const pg = usePaged<any>(list.data?.items, 10, undefined, status);
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); if (v) n.set(k, v); else n.delete(k); setSp(n); };
  return (
    <>
      <div className="pagehead">
        <div><h1>Requisitions</h1><p className="sub">Staffing requests from your accounts, with the best available matches.</p></div>
        <div className="actions">{can("ops.write") && <button className="btn pri" onClick={() => set("new", "1")}><Icon name="plus" /> New requisition</button>}</div>
      </div>
      <div className="toolbar chips">
        {["Open", "Filled", "Cancelled"].map((s) => <button key={s} className={`chip${status === s ? " on" : ""}`} onClick={() => set("status", s)}>{s}</button>)}
      </div>
      <ErrorBox error={list.error} />
      {list.isLoading ? <Loading /> : (
        <div className="card tablewrap">
          <table className="stack-t">
            <thead><tr><th>#</th><th>Account</th><th>Type</th><th>Shift</th><th>Days</th><th>Employment</th><th>Start</th><th>Status</th></tr></thead>
            <tbody>{pg.rows.map((r: any) => (
              <tr key={r.id} onClick={() => nav(`/requisitions/${r.id}?${sp}`)}>
                <td>{r.id}</td><td>{r.account.name}</td>
                <td>{r.req_type}{r.replaces && <div className="muted small">replaces {r.replaces.name}</div>}</td>
                <td>{r.shift?.label ?? "—"}</td><td><Days days={r.days} /></td><td>{r.employment_type ?? "—"}</td>
                <td>{usDate(r.requested_start)}</td><td><StatusPill s={r.status} />{r.weekend && <Pill>Weekend</Pill>}{r.on_call && <Pill>On call</Pill>}</td>
              </tr>
            ))}</tbody>
          </table>
          {list.data.items.length === 0 && <Empty>No {status.toLowerCase()} requisitions.</Empty>}
          {pg.pager}
        </div>
      )}
      {sp.get("new") && <NewRequisition accountId={sp.get("account")} onClose={() => set("new", "")} />}
      {id && <RequisitionDrawer id={Number(id)} onClose={() => nav(`/requisitions?${sp}`)} />}
    </>
  );
}

function NewRequisition({ accountId, onClose }: { accountId: string | null; onClose: () => void }) {
  const lists = useLists();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const accounts = useQuery({ queryKey: ["accounts", "all"], queryFn: () => get("/accounts?limit=200") });
  const [f, setF] = useState<any>({ account_id: accountId ?? "", req_type: "New", shift_id: "", days: ["Mon", "Tue", "Wed", "Thu", "Fri"], weekend: false, on_call: false, employment_type: "Travel", requested_start: "", hourly_rate: "", stipend_mi: "", stipend_housing: "", scheduling_notes: "" });
  const [err, setErr] = useState<unknown>(null);
  const up = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  async function submit(e: FormEvent) {
    e.preventDefault();
    const n = (v: string) => (v === "" ? null : Number(v));
    try {
      const r = await post("/requisitions", { ...f, account_id: Number(f.account_id), shift_id: n(f.shift_id), hourly_rate: n(f.hourly_rate), stipend_mi: n(f.stipend_mi), stipend_housing: n(f.stipend_housing), requested_start: f.requested_start || null, scheduling_notes: f.scheduling_notes || null });
      toast("Requisition opened");
      void qc.invalidateQueries();
      nav(`/requisitions/${r.id}`);
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <Drawer title="New requisition" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn pri" form="newreq">Open requisition</button></>}>
      <form id="newreq" className="form" onSubmit={submit}>
        <Field label="Account" full><select className="input" required value={f.account_id} onChange={up("account_id")}><option value="">Choose an account</option>{(accounts.data?.items ?? []).map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></Field>
        <Field label="Shift"><select className="input" value={f.shift_id} onChange={up("shift_id")}><option value="">Any</option>{lists.data?.shifts.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}</select></Field>
        <Field label="Employment"><select className="input" value={f.employment_type} onChange={up("employment_type")}><option>Travel</option><option>Local</option></select></Field>
        <Field label="Working days" full><DayPicker value={f.days} onChange={(days) => setF({ ...f, days })} /></Field>
        <label className="checkbox"><input type="checkbox" checked={f.weekend} onChange={(e) => setF({ ...f, weekend: e.target.checked })} /> Weekend rotation</label>
        <label className="checkbox"><input type="checkbox" checked={f.on_call} onChange={(e) => setF({ ...f, on_call: e.target.checked })} /> On call</label>
        <Field label="Requested start"><input className="input" type="date" value={f.requested_start} onChange={up("requested_start")} /></Field>
        <Field label="Hourly rate (USD)"><input className="input" type="number" min={0} step="0.01" value={f.hourly_rate} onChange={up("hourly_rate")} /></Field>
        <Field label="M&IE stipend (USD/day)"><input className="input" type="number" min={0} value={f.stipend_mi} onChange={up("stipend_mi")} /></Field>
        <Field label="Housing stipend (USD/month)"><input className="input" type="number" min={0} value={f.stipend_housing} onChange={up("stipend_housing")} /></Field>
        <Field label="Scheduling notes" full><textarea className="input" value={f.scheduling_notes} onChange={up("scheduling_notes")} /></Field>
        <div className="full"><ErrorBox error={err} /></div>
      </form>
    </Drawer>
  );
}

function RequisitionDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const { can } = useSession();
  const nav = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const d = useQuery({ queryKey: ["requisition", id], queryFn: () => get(`/requisitions/${id}/matches?limit=8`) });
  const [err, setErr] = useState<unknown>(null);
  if (d.isLoading) return <Drawer title="Requisition" onClose={onClose}><Loading /></Drawer>;
  if (d.error) return <Drawer title="Requisition" onClose={onClose}><ErrorBox error={d.error} /></Drawer>;
  const r = d.data.requisition;
  return (
    <Drawer wide title={`Requisition #${r.id}`} sub={<>{r.account.name} · <StatusPill s={r.status} /></>} onClose={onClose}
      footer={can("ops.write") && r.status === "Open" ? (
        <button className="btn" onClick={() => patch(`/requisitions/${r.id}`, { status: "Cancelled" }).then(() => { toast("Requisition cancelled"); void qc.invalidateQueries(); onClose(); }, setErr)}>Cancel requisition</button>
      ) : undefined}>
      <dl className="kv">
        <dt>Type</dt><dd>{r.req_type}{r.replaces && ` (replaces ${r.replaces.name})`}</dd>
        <dt>Shift</dt><dd>{r.shift?.label ?? "Any"}</dd>
        <dt>Days</dt><dd><Days days={r.days} /> {r.weekend && <Pill>Weekend</Pill>} {r.on_call && <Pill>On call</Pill>}</dd>
        <dt>Employment</dt><dd>{r.employment_type ?? "—"}</dd>
        <dt>Requested start</dt><dd>{usDate(r.requested_start)}</dd>
        {"hourly_rate" in r && <><dt>Rate / stipends</dt><dd>{money(r.hourly_rate)}/hr · M&IE {money(r.stipend_mi)} · housing {money(r.stipend_housing)}</dd></>}
        {r.scheduling_notes && <><dt>Notes</dt><dd>{r.scheduling_notes}</dd></>}
        {r.filled_by && <><dt>Filled by</dt><dd>{r.filled_by.name}</dd></>}
      </dl>
      <ErrorBox error={err} />
      {r.status === "Open" && (<>
        <div className="section-title">Best matches</div>
        <p className="muted small">Ranked by location, preferred shift and completed credentials. Only technicians without an active placement are shown.</p>
        <div className="list card">
          {d.data.matches.map((m: any) => (
            <div className="item" key={m.technician_id} style={{ cursor: "default" }}>
              <div className="grow">
                <a href="#" onClick={(e) => { e.preventDefault(); nav(`/technicians/${m.technician_id}`); }}>{m.name}</a> <span className="muted small">· {m.home}</span>
                <div className="muted small">{m.reasons.join(" · ")}</div>
              </div>
              <span className={`pill ${m.score >= 70 ? "p-ok" : m.score >= 45 ? "p-info" : ""}`}>{m.score}</span>
              {can("ops.write") && <button className="btn sm" onClick={() => nav(`/placements?new=1&technician=${m.technician_id}&requisition=${r.id}`)}>Place</button>}
            </div>
          ))}
          {d.data.matches.length === 0 && <Empty>No available technicians right now.</Empty>}
        </div>
      </>)}
    </Drawer>
  );
}
