import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, get, post, put, qs } from "../api";
import DocumentViewer from "../components/DocumentViewer";
import { ago, initials, money, todayIso, usDate, US_STATES } from "../format";
import { useLists, useSession } from "../session";
import { DayPicker, DaysLeft, Drawer, Empty, ErrorBox, Field, Icon, Loading, Pager, Pill, StatusPill, useToast } from "../components/ui";

export default function Technicians() {
  const { id } = useParams();
  const [sp, setSp] = useSearchParams();
  const nav = useNavigate();
  const { can } = useSession();
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [limit, setLimit] = useState(25);
  const status = sp.get("status") ?? "";
  const placement = sp.get("placement") ?? "";
  const [adding, setAdding] = useState(sp.get("new") === "1");
  const list = useQuery({
    queryKey: ["technicians", q, status, placement, limit, offset],
    queryFn: () => get(`/technicians${qs({ q, status, placement, limit, offset })}`),
  });
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); if (v) n.set(k, v); else n.delete(k); setSp(n); setOffset(0); };

  return (
    <>
      <div className="pagehead">
        <div><h1>Technicians</h1><p className="sub">Everyone in your workforce, where they are and what they still need.</p></div>
        <div className="actions">{can("ops.write") && <button className="btn pri" onClick={() => setAdding(true)}><Icon name="plus" /> Add technician</button>}</div>
      </div>
      <div className="toolbar">
        <input className="input" placeholder="Search name, city or email" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0); }} aria-label="Search" />
        <div className="chips">
          {[["", "All"], ["Active", "Active"], ["Prospect", "Prospects"], ["Terminated", "Terminated"]].map(([v, l]) => (
            <button key={l} className={`chip${status === v ? " on" : ""}`} onClick={() => set("status", v)}>{l}</button>
          ))}
        </div>
        <select className="input" value={placement} onChange={(e) => set("placement", e.target.value)} aria-label="Placement">
          <option value="">Placed or not</option><option value="placed">Currently placed</option><option value="unassigned">Unassigned</option>
        </select>
      </div>
      {list.error && <ErrorBox error={list.error} />}
      {list.isLoading ? <Loading /> : list.data && (
        <div className="card tablewrap">
          <table className="stack-t">
            <thead><tr><th>Name</th><th>Home</th><th>Status</th><th>Current placement</th><th>Ends</th><th>Credentials</th></tr></thead>
            <tbody>
              {list.data.items.map((t: any) => (
                <tr key={t.id} onClick={() => nav(`/technicians/${t.id}${window.location.search}`)}>
                  <td><div className="row"><span className="avatar" style={{ width: 28, height: 28, fontSize: 11 }}>{initials(t.full_name)}</span>{t.full_name}</div></td>
                  <td>{t.home_city ? `${t.home_city}, ${t.home_state ?? ""}` : "—"}</td>
                  <td><StatusPill s={t.workforce_status} /></td>
                  <td>{t.current_placement ? t.current_placement.account.name : <span className="muted">Unassigned</span>}</td>
                  <td>{t.current_placement ? <DaysLeft days={t.current_placement.days_left} severity={t.current_placement.severity} /> : "—"}</td>
                  <td><span className={`pill ${t.credentials_complete === t.credentials_total ? "p-ok" : ""}`}>{t.credentials_complete}/{t.credentials_total}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
          {list.data.items.length === 0 && <Empty>No technicians match these filters.</Empty>}
          <Pager total={list.data.total} limit={limit} offset={offset} onChange={setOffset} onLimit={(n) => { setLimit(n); setOffset(0); }} />
        </div>
      )}
      {adding && <AddTechnician onClose={() => setAdding(false)} onDone={(tid) => { setAdding(false); nav(`/technicians/${tid}`); }} />}
      {id && <TechnicianDrawer id={Number(id)} onClose={() => nav(`/technicians${window.location.search}`)} />}
    </>
  );
}

/* ------------------------------------------------------------------ add technician (+ link to account/requisition) */
function AddTechnician({ onClose, onDone }: { onClose: () => void; onDone: (id: number) => void }) {
  const lists = useLists();
  const toast = useToast();
  const qc = useQueryClient();
  const accounts = useQuery({ queryKey: ["accounts", "all"], queryFn: () => get("/accounts?limit=200") });
  const reqs = useQuery({ queryKey: ["requisitions", "Open"], queryFn: () => get("/requisitions?status=Open&limit=200") });
  const [f, setF] = useState<any>({ full_name: "", email: "", phone: "", home_city: "", home_state: "", workforce_status: "Active", preferred_shift_id: "", travel_radius_miles: "" });
  const [link, setLink] = useState<"none" | "place" | "onboard">("none");
  const [a, setA] = useState<any>({ target: "requisition", account_id: "", requisition_id: "", start_date: todayIso(), end_date: "", director_id: "", shift_id: "", days: ["Mon", "Tue", "Wed", "Thu", "Fri"], employment_type: "Travel" });
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const up = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  const upA = (k: string) => (e: any) => setA({ ...a, [k]: e.target.value });
  const req = (reqs.data?.items ?? []).find((r: any) => String(r.id) === a.requisition_id);
  useEffect(() => { // a requisition pre-fills shift, days and employment
    if (req) setA((x: any) => ({ ...x, shift_id: req.shift ? String(req.shift.id) : x.shift_id, days: req.days?.length ? req.days : x.days, employment_type: req.employment_type ?? x.employment_type, start_date: req.requested_start ?? x.start_date }));
  }, [a.requisition_id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    const n = (v: string) => (v ? Number(v) : null);
    const body: any = { ...f, preferred_shift_id: n(f.preferred_shift_id), travel_radius_miles: n(f.travel_radius_miles) };
    for (const k of ["email", "phone", "home_city", "home_state"]) if (!body[k]) body[k] = null;
    if (link !== "none") {
      body.assignment = {
        mode: link,
        account_id: a.target === "account" ? n(a.account_id) : null,
        requisition_id: a.target === "requisition" ? n(a.requisition_id) : null,
        start_date: a.start_date || null, end_date: a.end_date || null,
        ...(link === "place" ? { director_id: n(a.director_id), shift_id: n(a.shift_id), days: a.days } : {}),
        employment_type: a.employment_type || null,
      };
    }
    try {
      const t = await post("/technicians", body);
      toast(`${t.full_name} added${link === "place" ? " and placed" : link === "onboard" ? " and onboarding started" : ""}`);
      void qc.invalidateQueries();
      onDone(t.id);
    } catch (x) {
      setErr(x);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer title="Add technician" sub="Create the profile and, optionally, link them to an account or requisition." onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn pri" form="addtech" disabled={busy}>{busy ? "Saving…" : "Add technician"}</button></>}>
      <form id="addtech" className="form" onSubmit={submit}>
        <Field label="Full name" full><input className="input" required minLength={2} value={f.full_name} onChange={up("full_name")} /></Field>
        <Field label="Email"><input className="input" type="email" value={f.email} onChange={up("email")} /></Field>
        <Field label="Phone" hint="US number"><input className="input" inputMode="tel" placeholder="(555) 555-0100" value={f.phone} onChange={up("phone")} /></Field>
        <Field label="Home city"><input className="input" value={f.home_city} onChange={up("home_city")} /></Field>
        <Field label="State">
          <select className="input" value={f.home_state} onChange={up("home_state")}><option value="">—</option>{US_STATES.map((s) => <option key={s}>{s}</option>)}</select>
        </Field>
        <Field label="Status">
          <select className="input" value={f.workforce_status} onChange={up("workforce_status")}><option>Active</option><option>Prospect</option></select>
        </Field>
        <Field label="Preferred shift">
          <select className="input" value={f.preferred_shift_id} onChange={up("preferred_shift_id")}><option value="">—</option>{lists.data?.shifts.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}</select>
        </Field>
        <Field label="Travel radius (miles)"><input className="input" type="number" min={0} value={f.travel_radius_miles} onChange={up("travel_radius_miles")} /></Field>

        <div className="full">
          <div className="section-title">Link to an account or requisition</div>
          <div className="seg" role="radiogroup">
            {([["none", "Not yet"], ["place", "Place now"], ["onboard", "Start onboarding"]] as const).map(([v, l]) => (
              <button type="button" key={v} className={link === v ? "on" : ""} aria-pressed={link === v} onClick={() => setLink(v)}>{l}</button>
            ))}
          </div>
          <p className="muted small" style={{ marginTop: 6 }}>
            {link === "place" ? "Creates the placement now. A technician can only be at one account at a time." :
              link === "onboard" ? "Starts background, medical and competency checks for that account first." : "You can place them later from their profile."}
          </p>
        </div>
        {link !== "none" && (
          <>
            <Field label="Link by" full>
              <div className="seg">
                <button type="button" className={a.target === "requisition" ? "on" : ""} onClick={() => setA({ ...a, target: "requisition" })}>Open requisition</button>
                <button type="button" className={a.target === "account" ? "on" : ""} onClick={() => setA({ ...a, target: "account" })}>Account</button>
              </div>
            </Field>
            {a.target === "requisition" ? (
              <Field label="Requisition" full hint={req ? `${req.account.name} · ${req.shift?.label ?? "any shift"} · ${req.employment_type ?? ""}` : undefined}>
                <select className="input" required value={a.requisition_id} onChange={upA("requisition_id")}>
                  <option value="">Choose an open requisition</option>
                  {(reqs.data?.items ?? []).map((r: any) => <option key={r.id} value={r.id}>#{r.id} · {r.account.name} · {r.req_type} · starts {usDate(r.requested_start)}</option>)}
                </select>
              </Field>
            ) : (
              <Field label="Account" full>
                <select className="input" required value={a.account_id} onChange={upA("account_id")}>
                  <option value="">Choose an account</option>
                  {(accounts.data?.items ?? []).map((x: any) => <option key={x.id} value={x.id}>{x.name} ({x.city}, {x.state})</option>)}
                </select>
              </Field>
            )}
            <Field label="Start date"><input className="input" type="date" required={link === "place"} value={a.start_date} onChange={upA("start_date")} /></Field>
            {link === "place" && <Field label="End date"><input className="input" type="date" value={a.end_date} min={a.start_date} onChange={upA("end_date")} /></Field>}
            <Field label="Employment">
              <select className="input" value={a.employment_type} onChange={upA("employment_type")}><option>Travel</option><option>Local</option></select>
            </Field>
            {link === "place" && (
              <>
                <Field label="Director">
                  <select className="input" value={a.director_id} onChange={upA("director_id")}><option value="">—</option>{lists.data?.directors.filter((d) => d.active).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
                </Field>
                <Field label="Shift">
                  <select className="input" value={a.shift_id} onChange={upA("shift_id")}><option value="">—</option>{lists.data?.shifts.filter((s) => s.active).map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}</select>
                </Field>
                <Field label="Working days" full><DayPicker value={a.days} onChange={(days) => setA({ ...a, days })} /></Field>
              </>
            )}
          </>
        )}
        <div className="full"><ErrorBox error={err} /></div>
      </form>
    </Drawer>
  );
}

/* ------------------------------------------------------------------ technician profile */
function TechnicianDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const { can } = useSession();
  const t = useQuery({ queryKey: ["technician", id], queryFn: () => get(`/technicians/${id}`) });
  const [tab, setTab] = useState<"overview" | "credentials" | "documents" | "activity">("overview");
  const nav = useNavigate();
  if (t.isLoading) return <Drawer title="Technician" onClose={onClose}><Loading /></Drawer>;
  if (t.error) return <Drawer title="Technician" onClose={onClose}><ErrorBox error={t.error} /></Drawer>;
  const x = t.data;
  const p = x.current_placement;
  return (
    <Drawer wide title={x.full_name} sub={<><StatusPill s={x.workforce_status} /> {x.home_city && `· ${x.home_city}, ${x.home_state}`}</>} onClose={onClose}>
      <div className="tabs">
        {(["overview", "credentials", "documents", "activity"] as const).map((k) => (
          <a key={k} href="#" className={tab === k ? "on" : ""} onClick={(e) => { e.preventDefault(); setTab(k); }}>{k[0].toUpperCase() + k.slice(1)}</a>
        ))}
      </div>
      {tab === "overview" && (
        <div className="stack">
          {p ? (
            <div className="card pad" style={{ cursor: "pointer" }} onClick={() => nav(`/placements/${p.id}`)}>
              <div className="row between"><h3>{p.account.name}</h3><StatusPill s={p.status} /></div>
              <p className="muted small">{usDate(p.start_date)} – {usDate(p.end_date)} · {p.shift?.label ?? "No shift"} · {p.employment_type ?? ""}</p>
              <div className="row" style={{ marginTop: 8 }}><DaysLeft days={p.days_left} severity={p.severity} />{p.renewal_stage && <Pill kind="p-info">{p.renewal_stage}</Pill>}</div>
            </div>
          ) : <div className="banner info">Not placed right now. {can("ops.write") && <a href="#" onClick={(e) => { e.preventDefault(); nav(`/placements?new=1&technician=${x.id}`); }}>Place this technician</a>}</div>}
          <dl className="kv">
            <dt>Email</dt><dd>{x.email ?? "—"}</dd>
            <dt>Phone</dt><dd>{x.phone ?? "—"}</dd>
            <dt>Preferred shift</dt><dd>{x.preferred_shift?.label ?? "—"}</dd>
            <dt>Travel radius</dt><dd>{x.travel_radius_miles != null ? `${x.travel_radius_miles} miles` : "—"}</dd>
            <dt>Annual competency</dt><dd>{usDate(x.annual_competency_due)}</dd>
            {"pay_rate" in x && <><dt>Pay / bill rate</dt><dd>{money(x.pay_rate)} / {money(x.bill_rate)}</dd></>}
            {x.termination_reason && <><dt>Termination reason</dt><dd>{x.termination_reason}</dd></>}
          </dl>
          {x.notes && <div className="bubble small">{x.notes}</div>}
          <div className="section-title">Placement history</div>
          {x.placements.length === 0 ? <p className="muted">No placements yet.</p> : (
            <div className="list card">
              {x.placements.map((h: any) => (
                <div className="item" key={h.id} onClick={() => nav(`/placements/${h.id}`)}>
                  <div className="grow">{h.account.name}<div className="muted small">{usDate(h.start_date)} – {usDate(h.end_date)}</div></div>
                  <StatusPill s={h.status} />
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      {tab === "credentials" && <Credentials tech={x} onSaved={() => void t.refetch()} />}
      {tab === "documents" && <Documents techId={x.id} />}
      {tab === "activity" && <Activity techId={x.id} />}
    </Drawer>
  );
}

function Credentials({ tech, onSaved }: { tech: any; onSaved: () => void }) {
  const { can } = useSession();
  const [edit, setEdit] = useState<any>(null);
  const [err, setErr] = useState<unknown>(null);
  const toast = useToast();
  async function save() {
    setErr(null);
    try {
      await put(`/technicians/${tech.id}/credentials/${edit.credential_type_id}`, {
        status: edit.status, completed_on: edit.completed_on || null, expires_on: edit.expires_on || null, number: edit.number || null,
      });
      toast("Credential updated");
      setEdit(null);
      onSaved();
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <div className="card tablewrap">
      <table className="stack-t">
        <thead><tr><th>Credential</th><th>Status</th><th>Completed</th><th>Expires</th><th></th></tr></thead>
        <tbody>
          {tech.credentials.map((c: any) => edit?.credential_type_id === c.credential_type_id ? (
            <tr key={c.credential_type_id}>
              <td>{c.name}</td>
              <td><select className="input" value={edit.status} onChange={(e) => setEdit({ ...edit, status: e.target.value })}>{["Pending", "Complete", "Expired", "Waived"].map((s) => <option key={s}>{s}</option>)}</select></td>
              <td><input className="input" type="date" value={edit.completed_on ?? ""} onChange={(e) => setEdit({ ...edit, completed_on: e.target.value })} /></td>
              <td><input className="input" type="date" value={edit.expires_on ?? ""} onChange={(e) => setEdit({ ...edit, expires_on: e.target.value })} disabled={!c.expires} /></td>
              <td><div className="row"><button className="btn pri sm" onClick={save}>Save</button><button className="btn sm" onClick={() => setEdit(null)}>Cancel</button></div></td>
            </tr>
          ) : (
            <tr key={c.credential_type_id}>
              <td>{c.name}</td><td><StatusPill s={c.status} /></td><td>{usDate(c.completed_on)}</td><td>{c.expires ? usDate(c.expires_on) : <span className="muted">n/a</span>}</td>
              <td>{can("ops.write") && <button className="btn sm" onClick={() => setEdit({ ...c })}>Update</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <ErrorBox error={err} />
    </div>
  );
}

const ACCEPT = [".pdf", ".doc", ".docx", ".xls", ".xlsx", ".png", ".jpg", ".jpeg", "application/pdf", "application/msword",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/vnd.ms-excel",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "image/png", "image/jpeg"].join(",");
function kindOf(ct: string): string {
  if (ct === "application/pdf") return "PDF";
  if (ct.includes("word") || ct === "application/msword") return "Word";
  if (ct.includes("sheet") || ct === "application/vnd.ms-excel") return "Excel";
  return "Image";
}

function Documents({ techId }: { techId: number }) {
  const { can } = useSession();
  const lists = useLists();
  const qc = useQueryClient();
  const toast = useToast();
  const docs = useQuery({
    queryKey: ["documents", techId], queryFn: () => get(`/technicians/${techId}/documents`),
    refetchInterval: (q) => ((q.state.data as any[] | undefined)?.some((d) => d.extraction_status === "queued") ? 3000 : false),
  });
  const [ct, setCt] = useState("");
  const [viewing, setViewing] = useState<{ id: number; filename: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  async function upload(file: File) {
    setBusy(true);
    setErr(null);
    const form = new FormData();
    form.append("file", file);
    if (ct) form.append("credential_type_id", ct);
    if (file.size > 15 * 1024 * 1024) {
      setBusy(false);
      return setErr(new Error("Files must be 15 MB or smaller."));
    }
    try {
      await api(`/technicians/${techId}/documents`, { method: "POST", form });
      toast("Document uploaded");
      void docs.refetch();
    } catch (x) {
      setErr(x);
    } finally {
      setBusy(false);
    }
  }
  async function apply(d: any) {
    const e = d.extraction;
    const type = lists.data?.credential_types.find((c) => c.name === e.credential_type) ?? lists.data?.credential_types.find((c) => c.id === d.credential_type_id);
    if (!type) return setErr(new Error("Choose which credential this document is for, then try again."));
    await put(`/technicians/${techId}/credentials/${type.id}`, { status: "Complete", completed_on: e.issued_on, expires_on: e.expires_on, number: e.number, document_id: d.id });
    toast(`${type.name} updated from the document`);
    void qc.invalidateQueries({ queryKey: ["technician", techId] });
  }
  return (
    <div className="stack">
      {can("ops.write") && (
        <div className="card pad">
          <div className="form">
            <Field label="This document is for">
              <select className="input" value={ct} onChange={(e) => setCt(e.target.value)}><option value="">Let AI suggest</option>{lists.data?.credential_types.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
            </Field>
            <Field label="File" hint="PDF, Word (.doc, .docx), Excel (.xls, .xlsx), PNG or JPEG, up to 15 MB. No macros or passwords.">
              <input className="input" type="file" accept={ACCEPT} disabled={busy} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void upload(f); }} />
            </Field>
          </div>
          <ErrorBox error={err} />
        </div>
      )}
      {docs.isLoading ? <Loading /> : (docs.data ?? []).length === 0 ? <Empty>No documents yet.</Empty> : (
        <div className="list card">
          {docs.data.map((d: any) => (
            <div key={d.id} className="item" style={{ cursor: "default", alignItems: "flex-start" }}>
              <div className="grow">
                <div className="row" style={{ gap: 8, flexWrap: "nowrap" }}>
                  <span className={`doc-kind k-${kindOf(d.content_type)}`}>{kindOf(d.content_type)}</span>
                  <a href="#" className="grow" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} onClick={(e) => { e.preventDefault(); setViewing({ id: d.id, filename: d.filename }); }}>{d.filename}</a>
                  <button className="btn sm" onClick={() => setViewing({ id: d.id, filename: d.filename })}>View</button>
                </div>
                <div className="muted small">{(d.size_bytes / 1024).toFixed(0)} KB · uploaded {ago(d.uploaded_at)}</div>
                {d.extraction_status === "queued" && <div className="small"><span className="spinner" /> Reading document…</div>}
                {d.extraction_status === "blocked" && <div className="banner warn small">{d.extraction?.error}</div>}
                {d.extraction_status === "failed" && <div className="muted small">{d.extraction?.error}</div>}
                {d.extraction_status === "done" && d.extraction && (
                  <div className="banner ai small" style={{ marginTop: 8, display: "block" }}>
                    <b>AI suggestion</b> ({d.extraction.confidence} confidence): {d.extraction.credential_type ?? "unknown type"}
                    {d.extraction.number && ` · #${d.extraction.number}`} · issued {usDate(d.extraction.issued_on)} · expires {usDate(d.extraction.expires_on)}
                    {d.extraction.holder_matches_technician === false && <div className="err">The name on the document doesn't match this technician. Check before applying.</div>}
                    {can("ops.write") && <div style={{ marginTop: 6 }}><button className="btn sm" onClick={() => void apply(d).catch(setErr)}>Review and apply</button></div>}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
      {viewing && <DocumentViewer docId={viewing.id} filename={viewing.filename} onClose={() => setViewing(null)} />}
    </div>
  );
}

function Activity({ techId }: { techId: number }) {
  const { can } = useSession();
  const a = useQuery({ queryKey: ["activity", techId], queryFn: () => get(`/technicians/${techId}/activity`) });
  const [note, setNote] = useState("");
  async function add() {
    if (!note.trim()) return;
    await post("/notes", { entity_type: "technician", entity_id: techId, body: note });
    setNote("");
    void a.refetch();
  }
  if (a.isLoading) return <Loading />;
  return (
    <div className="stack">
      {can("ops.write") && (
        <div className="row"><input className="input" placeholder="Add a note…" value={note} onChange={(e) => setNote(e.target.value)} onKeyDown={(e) => e.key === "Enter" && void add()} /><button className="btn" onClick={() => void add()}>Add</button></div>
      )}
      {a.data.notes.map((n: any) => <div key={n.id} className="bubble small"><b>{n.author}</b> <span className="muted">· {ago(n.at)}</span><p>{n.body}</p></div>)}
      <div className="list card">
        {a.data.events.map((e: any, i: number) => (
          <div key={i} className="item" style={{ cursor: "default" }}>
            <div className="grow">{e.summary}<div className="muted small">{e.actor} · {ago(e.at)}{e.channel !== "web" && ` · via ${e.channel}`}</div></div>
          </div>
        ))}
        {a.data.events.length === 0 && <Empty>No activity yet.</Empty>}
      </div>
    </div>
  );
}
