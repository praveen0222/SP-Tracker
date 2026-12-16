import { useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { del, get, patch, post, put, qs } from "../api";
import { usDate, US_STATES } from "../format";
import { useLists, useSession } from "../session";
import { DaysLeft, Drawer, Empty, ErrorBox, Field, Icon, Loading, StatusPill, usePaged, useToast } from "../components/ui";

export default function Accounts() {
  const { id } = useParams();
  const nav = useNavigate();
  const { can } = useSession();
  const [q, setQ] = useState("");
  const [archived, setArchived] = useState(false);
  const [editing, setEditing] = useState<any>(null);
  const list = useQuery({ queryKey: ["accounts", q, archived], queryFn: () => get(`/accounts${qs({ q, include_archived: archived, limit: 200 })}`) });
  const pg = usePaged<any>(list.data?.items, 12, [12, 24, 48], `${q}|${archived}`);
  return (
    <>
      <div className="pagehead">
        <div><h1>Accounts</h1><p className="sub">Hospitals you staff, with headcount and open slots.</p></div>
        <div className="actions">{can("ops.write") && <button className="btn pri" onClick={() => setEditing({})}><Icon name="plus" /> Add account</button>}</div>
      </div>
      <div className="toolbar">
        <input className="input" placeholder="Search accounts" value={q} onChange={(e) => setQ(e.target.value)} />
        <label className="checkbox"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Show archived</label>
      </div>
      <ErrorBox error={list.error} />
      {list.isLoading ? <Loading /> : (
        <div className="grid g3">
          {pg.rows.map((a: any) => {
            const pct = a.target_headcount ? Math.min(100, Math.round((100 * a.on_site) / a.target_headcount)) : 0;
            return (
              <div key={a.id} className="card tcard" onClick={() => nav(`/accounts/${a.id}`)}>
                <div className="row between"><h3>{a.name}</h3>{a.archived && <span className="pill">Archived</span>}</div>
                <p className="muted small">{a.city}, {a.state} · {a.primary_contact?.name ?? "No contact"}</p>
                <div className="row between small" style={{ marginTop: 10 }}><span>{a.on_site} on site of {a.target_headcount}</span>{a.open_slots > 0 && <span className="pill p-info">{a.open_slots} open</span>}</div>
                <div className="bar" style={{ marginTop: 6 }}><span style={{ width: `${pct}%` }} /></div>
                {a.inbound > 0 && <p className="small muted" style={{ marginTop: 6 }}>{a.inbound} inbound</p>}
              </div>
            );
          })}
          {list.data.items.length === 0 && <Empty>No accounts found.</Empty>}
        </div>
      )}
      {!list.isLoading && list.data?.items.length > 0 && <div className="card" style={{ marginTop: 16 }}>{pg.pager}</div>}
      {id && <AccountDrawer id={Number(id)} onClose={() => nav("/accounts")} onEdit={setEditing} />}
      {editing && <AccountForm acc={editing} onClose={() => setEditing(null)} />}
    </>
  );
}

function AccountDrawer({ id, onClose, onEdit }: { id: number; onClose: () => void; onEdit: (a: any) => void }) {
  const { can } = useSession();
  const nav = useNavigate();
  const a = useQuery({ queryKey: ["account", id], queryFn: () => get(`/accounts/${id}`) });
  const [contact, setContact] = useState<any>(null);
  const staff = usePaged<any>(a.data?.placements);
  const contacts = usePaged<any>(a.data?.contacts);
  if (a.isLoading) return <Drawer title="Account" onClose={onClose}><Loading /></Drawer>;
  if (a.error) return <Drawer title="Account" onClose={onClose}><ErrorBox error={a.error} /></Drawer>;
  const x = a.data;
  return (
    <Drawer wide title={x.name} sub={`${x.address ?? ""} ${x.city ?? ""}, ${x.state ?? ""} ${x.zip ?? ""}`} onClose={onClose}
      footer={can("ops.write") ? <><button className="btn" onClick={() => onEdit(x)}>Edit account</button><button className="btn pri" onClick={() => nav(`/requisitions?new=1&account=${x.id}`)}>Open requisition</button></> : undefined}>
      <div className="grid g3" style={{ marginBottom: 12 }}>
        <div className="card kpi"><div className="l">On site</div><div className="v">{x.on_site}</div></div>
        <div className="card kpi"><div className="l">Target</div><div className="v">{x.target_headcount}</div></div>
        <div className="card kpi"><div className="l">Open slots</div><div className="v">{x.open_slots}</div></div>
      </div>
      <div className="section-title">Staff</div>
      <div className="card tablewrap">
        <table className="stack-t"><thead><tr><th>Technician</th><th>Shift</th><th>Ends</th><th>Left</th><th>Status</th></tr></thead>
          <tbody>{staff.rows.map((p: any) => (
            <tr key={p.id} onClick={() => nav(`/placements/${p.id}`)}><td>{p.technician.name}</td><td>{p.shift?.label ?? "—"}</td><td>{usDate(p.end_date)}</td><td><DaysLeft days={p.days_left} severity={p.severity} /></td><td><StatusPill s={p.status} /></td></tr>
          ))}</tbody>
        </table>
        {x.placements.length === 0 && <Empty>No one placed here right now.</Empty>}
        {staff.pager}
      </div>
      {x.requisitions.length > 0 && (<>
        <div className="section-title">Open requisitions</div>
        <div className="list card">{x.requisitions.map((r: any) => (
          <div className="item" key={r.id} onClick={() => nav(`/requisitions/${r.id}`)}><div className="grow">#{r.id} · {r.req_type} · {r.shift?.label ?? "any shift"}</div><span className="muted small">starts {usDate(r.requested_start)}</span></div>
        ))}</div>
      </>)}
      <div className="section-title row between"><span>Contacts</span>{can("ops.write") && <button className="btn sm" onClick={() => setContact({})}>Add contact</button>}</div>
      <div className="list card">
        {contacts.rows.map((c: any) => (
          <div className="item" key={c.id} onClick={() => can("ops.write") && setContact(c)}>
            <div className="grow">{c.name} {c.is_primary && <span className="pill p-info">Primary</span>}<div className="muted small">{c.title ?? ""} {c.email && `· ${c.email}`} {c.phone && `· ${c.phone}`}</div></div>
            {c.receives_renewals && <span className="pill">Renewal emails</span>}
          </div>
        ))}
        {x.contacts.length === 0 && <Empty>No contacts yet.</Empty>}
        {contacts.pager}
      </div>
      {x.notes && <><div className="section-title">Notes</div><div className="bubble small">{x.notes}</div></>}
      {contact && <ContactForm accountId={x.id} c={contact} onClose={() => { setContact(null); void a.refetch(); }} />}
    </Drawer>
  );
}

function ContactForm({ accountId, c, onClose }: { accountId: number; c: any; onClose: () => void }) {
  const [f, setF] = useState<any>({ name: c.name ?? "", title: c.title ?? "", email: c.email ?? "", phone: c.phone ?? "", is_primary: c.is_primary ?? false, receives_renewals: c.receives_renewals ?? true });
  const [err, setErr] = useState<unknown>(null);
  const body = () => ({ ...f, title: f.title || null, email: f.email || null, phone: f.phone || null });
  async function save(e: FormEvent) {
    e.preventDefault();
    try {
      if (c.id) await put(`/accounts/${accountId}/contacts/${c.id}`, body());
      else await post(`/accounts/${accountId}/contacts`, body());
      onClose();
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <form className="card pad form" style={{ marginTop: 12 }} onSubmit={save}>
      <Field label="Name"><input className="input" required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
      <Field label="Title"><input className="input" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
      <Field label="Email"><input className="input" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
      <Field label="Phone"><input className="input" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></Field>
      <label className="checkbox"><input type="checkbox" checked={f.is_primary} onChange={(e) => setF({ ...f, is_primary: e.target.checked })} /> Primary contact</label>
      <label className="checkbox"><input type="checkbox" checked={f.receives_renewals} onChange={(e) => setF({ ...f, receives_renewals: e.target.checked })} /> Receives renewal emails</label>
      <div className="full row">
        <button className="btn pri">Save contact</button><button type="button" className="btn" onClick={onClose}>Cancel</button>
        {c.id && <button type="button" className="btn ghost" onClick={() => del(`/accounts/${accountId}/contacts/${c.id}`).then(onClose, setErr)}>Remove</button>}
      </div>
      <div className="full"><ErrorBox error={err} /></div>
    </form>
  );
}

function AccountForm({ acc, onClose }: { acc: any; onClose: () => void }) {
  const lists = useLists();
  const qc = useQueryClient();
  const toast = useToast();
  const [f, setF] = useState<any>({
    name: acc.name ?? "", address: acc.address ?? "", city: acc.city ?? "", state: acc.state ?? "", zip: acc.zip ?? "", phone: acc.phone ?? "",
    target_headcount: acc.target_headcount ?? 0, open_slots: acc.open_slots ?? 0, facility_deadline: acc.facility_deadline ?? "", archived: acc.archived ?? false,
    notes: acc.notes ?? "", requirement_ids: acc.requirement_ids ?? [],
  });
  const [err, setErr] = useState<unknown>(null);
  const up = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  async function save(e: FormEvent) {
    e.preventDefault();
    const body = { ...f, target_headcount: Number(f.target_headcount), open_slots: Number(f.open_slots) };
    for (const k of ["address", "city", "state", "zip", "phone", "facility_deadline", "notes"]) if (!body[k]) body[k] = null;
    try {
      if (acc.id) await patch(`/accounts/${acc.id}`, body);
      else await post("/accounts", body);
      toast("Account saved");
      void qc.invalidateQueries();
      onClose();
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <Drawer title={acc.id ? `Edit ${acc.name}` : "Add account"} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn pri" form="accf">Save</button></>}>
      <form id="accf" className="form" onSubmit={save}>
        <Field label="Hospital name" full><input className="input" required value={f.name} onChange={up("name")} /></Field>
        <Field label="Street address" full><input className="input" value={f.address} onChange={up("address")} /></Field>
        <Field label="City"><input className="input" value={f.city} onChange={up("city")} /></Field>
        <Field label="State"><select className="input" value={f.state} onChange={up("state")}><option value="">—</option>{US_STATES.map((s) => <option key={s}>{s}</option>)}</select></Field>
        <Field label="ZIP"><input className="input" pattern="\d{5}(-\d{4})?" value={f.zip} onChange={up("zip")} /></Field>
        <Field label="Phone"><input className="input" value={f.phone} onChange={up("phone")} /></Field>
        <Field label="Target headcount"><input className="input" type="number" min={0} value={f.target_headcount} onChange={up("target_headcount")} /></Field>
        <Field label="Open slots"><input className="input" type="number" min={0} value={f.open_slots} onChange={up("open_slots")} /></Field>
        <Field label="Facility deadline"><input className="input" type="date" value={f.facility_deadline} onChange={up("facility_deadline")} /></Field>
        <Field label="Required credentials" full hint="Added to every technician placed here">
          <div className="chips">{lists.data?.credential_types.filter((c) => c.active).map((c) => {
            const on = f.requirement_ids.includes(c.id);
            return <button type="button" key={c.id} className={`chip${on ? " on" : ""}`} onClick={() => setF({ ...f, requirement_ids: on ? f.requirement_ids.filter((x: number) => x !== c.id) : [...f.requirement_ids, c.id] })}>{c.name}</button>;
          })}</div>
        </Field>
        <Field label="Notes" full><textarea className="input" value={f.notes} onChange={up("notes")} /></Field>
        {acc.id && <label className="checkbox full"><input type="checkbox" checked={f.archived} onChange={(e) => setF({ ...f, archived: e.target.checked })} /> Archived</label>}
        <div className="full"><ErrorBox error={err} /></div>
      </form>
    </Drawer>
  );
}
