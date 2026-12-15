import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { get, post } from "../api";
import { ago, US_STATES } from "../format";
import { useLists, useSession } from "../session";
import { Drawer, ErrorBox, Field, Icon, Loading, Pill, useToast } from "../components/ui";

const STAGES = ["Contacted", "Interested", "Screened", "Offer sent", "Offer accepted"];

export default function Recruitment() {
  const { can } = useSession();
  const qc = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const leads = useQuery({ queryKey: ["leads"], queryFn: () => get("/leads") });

  async function move(l: any, stage: string) {
    setErr(null);
    try {
      await post(`/leads/${l.id}/stage`, { stage });
      toast(stage === "Offer accepted" ? `${l.full_name} accepted. Profile and onboarding created.` : `${l.full_name} moved to ${stage}`);
      void qc.invalidateQueries();
    } catch (e) {
      setErr(e);
    }
  }

  return (
    <>
      <div className="pagehead">
        <div><h1>Recruitment</h1><p className="sub">Candidates from first contact to accepted offer. Accepting an offer creates the technician and starts onboarding.</p></div>
        <div className="actions">{can("ops.write") && <button className="btn pri" onClick={() => setAdding(true)}><Icon name="plus" /> Add candidate</button>}</div>
      </div>
      <ErrorBox error={err ?? leads.error} />
      {leads.isLoading ? <Loading /> : (
        <div className="kanban">
          {STAGES.map((s) => {
            const items = leads.data.items.filter((l: any) => l.stage === s);
            return (
              <div className="col" key={s}>
                <h3>{s}<Pill>{items.length}</Pill></h3>
                {items.map((l: any) => (
                  <div className="kcard" key={l.id}>
                    <div className="nm">{l.full_name}</div>
                    <div className="muted small">{l.home_city ? `${l.home_city}, ${l.home_state}` : "—"} · {l.source ?? "—"}</div>
                    {l.requisition && <div className="small">For {l.requisition.account} (#{l.requisition.id})</div>}
                    <div className="muted small">{l.recruiter ?? "Unassigned"} · {ago(l.stage_changed_at)}</div>
                    {can("ops.write") && s !== "Offer accepted" && (
                      <select className="input" style={{ marginTop: 8, height: 34 }} value="" aria-label="Move candidate" onChange={(e) => e.target.value && void move(l, e.target.value)}>
                        <option value="">Move to…</option>
                        {[...STAGES, "Closed"].filter((x) => x !== s).map((x) => <option key={x}>{x}</option>)}
                      </select>
                    )}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      )}
      {adding && <AddLead onClose={() => setAdding(false)} />}
    </>
  );
}

function AddLead({ onClose }: { onClose: () => void }) {
  const lists = useLists();
  const qc = useQueryClient();
  const reqs = useQuery({ queryKey: ["requisitions", "Open"], queryFn: () => get("/requisitions?status=Open&limit=200") });
  const [f, setF] = useState<any>({ full_name: "", phone: "", email: "", home_city: "", home_state: "", hire_type: "Travel", source: "", recruiter_id: "", requisition_id: "", note: "" });
  const [err, setErr] = useState<unknown>(null);
  const up = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  async function submit(e: FormEvent) {
    e.preventDefault();
    const body: any = { ...f, recruiter_id: f.recruiter_id ? Number(f.recruiter_id) : null, requisition_id: f.requisition_id ? Number(f.requisition_id) : null };
    for (const k of ["phone", "email", "home_city", "home_state", "source", "note"]) if (!body[k]) body[k] = null;
    try {
      await post("/leads", body);
      void qc.invalidateQueries({ queryKey: ["leads"] });
      onClose();
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <Drawer title="Add candidate" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn pri" form="addlead">Add</button></>}>
      <form id="addlead" className="form" onSubmit={submit}>
        <Field label="Full name" full><input className="input" required value={f.full_name} onChange={up("full_name")} /></Field>
        <Field label="Phone"><input className="input" value={f.phone} onChange={up("phone")} /></Field>
        <Field label="Email"><input className="input" type="email" value={f.email} onChange={up("email")} /></Field>
        <Field label="City"><input className="input" value={f.home_city} onChange={up("home_city")} /></Field>
        <Field label="State"><select className="input" value={f.home_state} onChange={up("home_state")}><option value="">—</option>{US_STATES.map((s) => <option key={s}>{s}</option>)}</select></Field>
        <Field label="Hire type"><select className="input" value={f.hire_type} onChange={up("hire_type")}><option>Travel</option><option>Local</option></select></Field>
        <Field label="Source"><input className="input" placeholder="Indeed, referral…" value={f.source} onChange={up("source")} /></Field>
        <Field label="Recruiter"><select className="input" value={f.recruiter_id} onChange={up("recruiter_id")}><option value="">Me</option>{lists.data?.recruiters.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></Field>
        <Field label="For requisition"><select className="input" value={f.requisition_id} onChange={up("requisition_id")}><option value="">None</option>{(reqs.data?.items ?? []).map((r: any) => <option key={r.id} value={r.id}>#{r.id} · {r.account.name}</option>)}</select></Field>
        <Field label="Note" full><textarea className="input" value={f.note} onChange={up("note")} /></Field>
        <div className="full"><ErrorBox error={err} /></div>
      </form>
    </Drawer>
  );
}
