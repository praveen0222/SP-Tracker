import { useEffect, useState, type FormEvent } from "react";
import { Navigate, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { get, post, put, qs } from "../api";
import { ago, usDate, usDateTime } from "../format";
import { useLists, useSession } from "../session";
import { Drawer, Empty, ErrorBox, Field, Loading, Pager, Pill, usePaged, useToast } from "../components/ui";

const TABS: [string, string][] = [["users", "Users"], ["lists", "Lists"], ["alerts", "Alert thresholds"], ["notifier", "Notifier"], ["jobs", "Jobs"], ["ai", "AI"], ["audit", "Audit log"]];

export default function Admin() {
  const { tab = "users" } = useParams();
  const { can } = useSession();
  const nav = useNavigate();
  if (!can("admin")) return <Navigate to="/" replace />;
  return (
    <>
      <div className="pagehead"><div><h1>Admin</h1><p className="sub">Users, reference lists, alerts, the notifier report, jobs and AI.</p></div></div>
      <div className="tabs">{TABS.map(([k, l]) => <a key={k} href="#" className={tab === k ? "on" : ""} onClick={(e) => { e.preventDefault(); nav(`/admin/${k}`); }}>{l}</a>)}</div>
      {tab === "users" && <Users />}
      {tab === "lists" && <ListsTab />}
      {tab === "alerts" && <Thresholds />}
      {tab === "notifier" && <Notifier />}
      {tab === "jobs" && <Jobs />}
      {tab === "ai" && <AiUsage />}
      {tab === "audit" && <Audit />}
    </>
  );
}

/* ---------------- users ---------------- */
function Users() {
  const users = useQuery({ queryKey: ["users"], queryFn: () => get("/admin/users") });
  const [edit, setEdit] = useState<any>(null);
  const pg = usePaged<any>(users.data);
  return (
    <>
      <div className="toolbar"><button className="btn pri" onClick={() => setEdit({ role: "recruiter", is_active: true })}>Invite user</button></div>
      {users.isLoading ? <Loading /> : (
        <div className="card tablewrap"><table className="stack-t">
          <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th>Sign-in</th></tr></thead>
          <tbody>{pg.rows.map((u: any) => (
            <tr key={u.id} onClick={() => setEdit(u)}><td>{u.name}</td><td>{u.email}</td><td>{u.role}</td>
              <td><Pill kind={u.is_active ? "p-ok" : ""}>{u.is_active ? "Active" : "Disabled"}</Pill></td><td>{u.sso_linked ? "Microsoft" : "Invited"}</td></tr>
          ))}</tbody>
        </table>{pg.pager}</div>
      )}
      {edit && <UserForm u={edit} onClose={() => { setEdit(null); void users.refetch(); }} />}
    </>
  );
}

function UserForm({ u, onClose }: { u: any; onClose: () => void }) {
  const { config } = useSession();
  const lists = useLists();
  const [f, setF] = useState<any>({ email: u.email ?? "", name: u.name ?? "", role: u.role, is_active: u.is_active, director_id: u.director_id ?? "", password: "" });
  const [err, setErr] = useState<unknown>(null);
  async function save(e: FormEvent) {
    e.preventDefault();
    const body = { ...f, director_id: f.director_id ? Number(f.director_id) : null, password: f.password || null };
    try {
      if (u.id) await put(`/admin/users/${u.id}`, body);
      else await post("/admin/users", body);
      onClose();
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <Drawer title={u.id ? `Edit ${u.name}` : "Invite user"} sub={config.mode === "entra" ? "They sign in with their Microsoft work account." : undefined} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn pri" form="userf">Save</button></>}>
      <form id="userf" className="form" onSubmit={save}>
        <Field label="Name" full><input className="input" required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Work email" full><input className="input" type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Role">
          <select className="input" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>{["admin", "recruiter", "director", "viewer", "finance"].map((r) => <option key={r}>{r}</option>)}</select>
        </Field>
        {f.role === "director" && (
          <Field label="Director record"><select className="input" value={f.director_id} onChange={(e) => setF({ ...f, director_id: e.target.value })}><option value="">—</option>{lists.data?.directors.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field>
        )}
        {config.mode === "local" && <Field label="Password" hint="Development sign-in only (10+ characters)"><input className="input" type="password" minLength={10} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>}
        <label className="checkbox full"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Active</label>
        <div className="full"><ErrorBox error={err} /></div>
      </form>
    </Drawer>
  );
}

/* ---------------- lists ---------------- */
function ListsTab() {
  const lists = useLists();
  const qc = useQueryClient();
  const [edit, setEdit] = useState<{ kind: string; item: any } | null>(null);
  if (lists.isLoading || !lists.data) return <Loading />;
  const L = lists.data;
  const section = (kind: string, title: string, rows: any[], cols: [string, (r: any) => any][], blank: any) => (
    <div className="card" key={kind}>
      <div className="sec-h"><h3>{title}</h3><button className="btn sm act" onClick={() => setEdit({ kind, item: blank })}>Add</button></div>
      <table><tbody>{rows.map((r) => (
        <tr key={r.id} onClick={() => setEdit({ kind, item: r })}>{cols.map(([k, fn]) => <td key={k}>{fn(r)}</td>)}<td>{!r.active && <Pill>Inactive</Pill>}</td></tr>
      ))}</tbody></table>
    </div>
  );
  return (
    <div className="grid g2">
      {section("shifts", "Shifts", L.shifts, [["l", (r) => r.label], ["t", (r) => `${r.start_time}–${r.end_time}`]], { label: "", start_time: "07:00", end_time: "15:30", active: true })}
      {section("directors", "Directors", L.directors, [["n", (r) => r.name], ["r", (r) => r.region ?? "—"], ["e", (r) => r.email ?? "—"]], { name: "", active: true })}
      {section("credential-types", "Credential types", L.credential_types, [["n", (r) => r.name], ["x", (r) => (r.expires ? `renews every ${r.validity_months ?? "?"} months` : "no expiry")], ["d", (r) => (r.required_by_default ? "required" : "optional")]], { name: "", expires: false, required_by_default: true, active: true })}
      {edit && <ListForm kind={edit.kind} item={edit.item} onClose={() => { setEdit(null); void qc.invalidateQueries({ queryKey: ["lists"] }); }} />}
    </div>
  );
}

function ListForm({ kind, item, onClose }: { kind: string; item: any; onClose: () => void }) {
  const [f, setF] = useState<any>({ ...item });
  const [err, setErr] = useState<unknown>(null);
  const fields: Record<string, string[]> = { shifts: ["label", "start_time", "end_time", "notes"], directors: ["name", "email", "phone", "region"], "credential-types": ["name", "validity_months"] };
  const bools: Record<string, string[]> = { shifts: ["active"], directors: ["active"], "credential-types": ["expires", "required_by_default", "active"] };
  async function save(e: FormEvent) {
    e.preventDefault();
    const body: any = {};
    for (const k of fields[kind]) body[k] = f[k] === "" || f[k] === undefined ? null : k === "validity_months" ? Number(f[k]) : f[k];
    for (const k of bools[kind]) body[k] = !!f[k];
    try {
      if (item.id) await put(`/admin/lists/${kind}/${item.id}`, body);
      else await post(`/admin/lists/${kind}`, body);
      onClose();
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <Drawer title={item.id ? "Edit item" : "Add item"} onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn pri" form="listf">Save</button></>}>
      <form id="listf" className="form" onSubmit={save}>
        {fields[kind].map((k) => (
          <Field key={k} label={k.replace(/_/g, " ")}>
            <input className="input" type={k.endsWith("_time") ? "time" : k === "validity_months" ? "number" : k === "email" ? "email" : "text"} required={["label", "name", "start_time", "end_time"].includes(k)}
              value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
          </Field>
        ))}
        {bools[kind].map((k) => <label key={k} className="checkbox"><input type="checkbox" checked={!!f[k]} onChange={(e) => setF({ ...f, [k]: e.target.checked })} /> {k.replace(/_/g, " ")}</label>)}
        <div className="full"><ErrorBox error={err} /></div>
      </form>
    </Drawer>
  );
}

/* ---------------- thresholds ---------------- */
function Thresholds() {
  const toast = useToast();
  const qc = useQueryClient();
  const t = useQuery({ queryKey: ["thresholds"], queryFn: () => get("/admin/settings/thresholds") });
  const [f, setF] = useState<any>(null);
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => { if (t.data) setF(t.data); }, [t.data]);
  if (!f) return <Loading />;
  const labels: [string, string][] = [["critical", "Critical (days before end)"], ["urgent", "Urgent"], ["warning", "Heads up / renewal window opens"], ["competency_urgent", "Competency urgent"], ["competency_warning", "Competency heads up"], ["past_end_grace_days", "Auto-complete after past end (days)"]];
  return (
    <form className="card pad form" onSubmit={(e) => { e.preventDefault(); put("/admin/settings/thresholds", Object.fromEntries(Object.entries(f).map(([k, v]) => [k, Number(v)]))).then(() => { toast("Thresholds saved"); void qc.invalidateQueries(); }, setErr); }}>
      {labels.map(([k, l]) => <Field key={k} label={l}><input className="input" type="number" min={0} max={365} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>)}
      <div className="full"><button className="btn pri">Save thresholds</button></div>
      <div className="full"><ErrorBox error={err} /></div>
    </form>
  );
}

/* ---------------- notifier ---------------- */
const SECTION_LABELS: Record<string, string> = { expiring: "Contracts ending soon", past_end: "Past end – review", renewals: "Renewals in progress", onboarding: "Onboarding", credentials: "Credentials expiring", requisitions: "Open requisitions" };
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function Notifier() {
  const toast = useToast();
  const st = useQuery({ queryKey: ["notifier"], queryFn: () => get("/admin/notifier") });
  const [f, setF] = useState<any>(null);
  const [recips, setRecips] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [who, setWho] = useState("");
  useEffect(() => { if (st.data) { setF(st.data.config); setRecips(st.data.config.recipients.join(", ")); } }, [st.data]);
  if (!f || !st.data) return <Loading />;
  const env = st.data.env;
  async function save(e: FormEvent) {
    e.preventDefault();
    setErr(null);
    const body = { auto_send: f.auto_send, frequency: f.frequency, weekday: Number(f.weekday), hour: Number(f.hour), recipients: recips.split(/[,;\s]+/).filter(Boolean), recipient_roles: f.recipient_roles, sections: f.sections, send_combined: f.send_combined, send_to_directors: f.send_to_directors, send_to_recruiters: f.send_to_recruiters };
    try {
      await put("/admin/notifier", body);
      toast("Notifier settings saved");
      void st.refetch();
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <div className="stack">
      {!env.email_enabled && <div className="banner warn"><div><b>Outgoing e-mail is switched off for this environment.</b><div className="small">Every e-mail (report, renewal requests, reminders) is saved but not sent. To send, set EMAIL_ENABLED=true and choose EMAIL_PROVIDER (acs or graph).</div></div></div>}
      {env.email_redirect_to && <div className="banner info"><div className="small"><b>Test mode:</b> every e-mail goes to {env.email_redirect_to} instead of the real recipients (EMAIL_REDIRECT_TO).</div></div>}
      {!env.notifier_enabled && <div className="banner warn"><div><b>The notifier is switched off for this environment.</b><div className="small">You can configure and preview the report. To send it, set NOTIFIER_ENABLED=true (and NOTIFIER_AUTO_SEND=true for scheduled sending) in the environment.</div></div></div>}
      <div className="split">
        <form className="card pad form" onSubmit={save}>
          <h3 className="full">Report email</h3>
          <p className="muted small full">A summary of everything that needs attention. Sent on a schedule or on demand.</p>
          <Field label="Who receives it" full>
            <div className="stack" style={{ gap: 6 }}>
              <label className="checkbox"><input type="checkbox" checked={f.send_combined !== false} onChange={(e) => setF({ ...f, send_combined: e.target.checked })} /> <span><b>Full report</b> to the roles and addresses below</span></label>
              <label className="checkbox"><input type="checkbox" checked={!!f.send_to_directors} onChange={(e) => setF({ ...f, send_to_directors: e.target.checked })} /> <span><b>Each director</b> gets only their own placements, accounts and people</span></label>
              <label className="checkbox"><input type="checkbox" checked={!!f.send_to_recruiters} onChange={(e) => setF({ ...f, send_to_recruiters: e.target.checked })} /> <span><b>Each recruiter</b> gets only the hires and candidates assigned to them</span></label>
              <div className="muted small">A personal report with nothing in it is not sent.</div>
            </div>
          </Field>
          <label className="checkbox full"><input type="checkbox" checked={f.auto_send} onChange={(e) => setF({ ...f, auto_send: e.target.checked })} /> Send automatically</label>
          <Field label="Frequency"><select className="input" value={f.frequency} onChange={(e) => setF({ ...f, frequency: e.target.value })}><option value="daily">Daily</option><option value="weekly">Weekly</option></select></Field>
          {f.frequency === "weekly" && <Field label="Day"><select className="input" value={f.weekday} onChange={(e) => setF({ ...f, weekday: e.target.value })}>{WEEKDAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}</select></Field>}
          <Field label={`Time (${st.data.timezone})`}><select className="input" value={f.hour} onChange={(e) => setF({ ...f, hour: e.target.value })}>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{((h + 11) % 12) + 1}:00 {h < 12 ? "AM" : "PM"}</option>)}</select></Field>
          <Field label="Also send to these roles" full>
            <div className="chips">{["admin", "director", "recruiter", "finance", "viewer"].map((r) => {
              const on = f.recipient_roles.includes(r);
              return <button type="button" key={r} className={`chip${on ? " on" : ""}`} onClick={() => setF({ ...f, recipient_roles: on ? f.recipient_roles.filter((x: string) => x !== r) : [...f.recipient_roles, r] })}>{r}</button>;
            })}</div>
          </Field>
          <Field label="Extra recipients" hint="Comma-separated email addresses" full><textarea className="input" value={recips} onChange={(e) => setRecips(e.target.value)} /></Field>
          <Field label="Sections" full>
            <div className="grid g2">{Object.keys(SECTION_LABELS).map((k) => (
              <label key={k} className="checkbox"><input type="checkbox" checked={!!f.sections[k]} onChange={(e) => setF({ ...f, sections: { ...f.sections, [k]: e.target.checked } })} /> {SECTION_LABELS[k]}</label>
            ))}</div>
          </Field>
          <div className="full row"><button className="btn pri">Save</button></div>
          <div className="full"><ErrorBox error={err} /></div>
        </form>
        <div className="card pad stack">
          <h3>Status</h3>
          <dl className="kv">
            <dt>Environment</dt><dd>{env.notifier_enabled ? <Pill kind="p-ok">Enabled</Pill> : <Pill>Disabled</Pill>} {env.notifier_auto_send ? <Pill kind="p-ok">Auto-send allowed</Pill> : <Pill>Auto-send off</Pill>}</dd>
            <dt>Automatic sending</dt><dd>{st.data.effective_auto_send ? "On" : "Off"}</dd>
            <dt>Last sent</dt><dd>{usDate(f.last_sent_on)}</dd>
            <dt>Outgoing e-mail</dt><dd>{env.email_enabled ? <Pill kind="p-ok">On</Pill> : <Pill>Off</Pill>}</dd>
            <dt>Email provider</dt><dd>{env.email_provider === "acs" ? "Azure Communication Services" : env.email_provider === "graph" ? "Microsoft 365 mailbox" : "Console (development)"}</dd>
            <dt>Sent from</dt><dd>{env.email_sender}</dd>
            <dt>Full report to</dt><dd>{f.send_combined === false ? "Off" : st.data.recipients_resolved.length ? st.data.recipients_resolved.join(", ") : "None yet"}</dd>
            <dt>Personal reports</dt><dd>{st.data.personal.length ? `${st.data.personal.length} (${st.data.personal.filter((p: any) => p.kind === "director").length} directors, ${st.data.personal.filter((p: any) => p.kind === "recruiter").length} recruiters)` : "Off"}</dd>
          </dl>
          {st.data.personal.length > 0 && (
            <Field label="Preview one person's report">
              <select className="input" value={who} onChange={(e) => setWho(e.target.value)}>
                <option value="">Full report</option>
                {st.data.personal.map((p: any) => <option key={`${p.kind}-${p.id}`} value={`${p.kind}:${p.id}`}>{p.kind === "director" ? "Director" : "Recruiter"}: {p.name} ({p.to.join(", ")})</option>)}
              </select>
            </Field>
          )}
          <div className="row">
            <button className="btn" onClick={() => get<string>(`/admin/notifier/preview${who ? `?kind=${who.split(":")[0]}&id=${who.split(":")[1]}` : ""}`).then(setPreview, setErr)}>Preview</button>
            <button className="btn pri" disabled={!env.notifier_enabled} title={env.notifier_enabled ? "" : "Enable NOTIFIER_ENABLED to send"}
              onClick={() => post("/admin/notifier/send-now").then((r) => { toast(r.email_enabled ? `${r.emails} report e-mail(s) sent to ${r.recipients.length} people` : `${r.emails} report e-mail(s) saved (e-mail is switched off)`); void st.refetch(); }, setErr)}>Send now</button>
          </div>
        </div>
      </div>
      {preview && (
        <Drawer wide title="Report preview" onClose={() => setPreview(null)}>
          {/* Sandboxed iframe: the server-rendered email is shown without running any script. */}
          <iframe title="Report preview" sandbox="" srcDoc={preview} style={{ width: "100%", height: "75vh", border: "1px solid var(--line)", borderRadius: 8, background: "#fff" }} />
        </Drawer>
      )}
    </div>
  );
}

/* ---------------- jobs ---------------- */
function Jobs() {
  const toast = useToast();
  const j = useQuery({ queryKey: ["jobs"], queryFn: () => get("/admin/jobs"), refetchInterval: 10_000 });
  const [err, setErr] = useState<unknown>(null);
  const pg = usePaged<any>(j.data?.recent);
  if (j.isLoading) return <Loading />;
  return (
    <div className="stack">
      <ErrorBox error={err} />
      <div className="grid g2">{j.data.jobs.map((x: any) => (
        <div className="card pad stack" key={x.job}>
          <div className="row between"><h3>{x.job.replace(/_/g, " ")}</h3>{x.last_run && <Pill kind={x.last_run.status === "ok" ? "p-ok" : x.last_run.status === "failed" ? "p-bad" : ""}>{x.last_run.status}</Pill>}</div>
          <p className="muted small">{x.description}</p>
          <p className="small">Last run: {x.last_run ? `${usDateTime(x.last_run.started_at)} (${x.last_run.trigger})` : "never"}</p>
          <div><button className="btn sm" onClick={() => post(`/admin/jobs/${x.job}/run`).then(() => { toast("Job queued"); setTimeout(() => void j.refetch(), 1500); }, setErr)}>Run now</button></div>
        </div>
      ))}</div>
      <div className="card tablewrap"><table className="stack-t">
        <thead><tr><th>Job</th><th>Trigger</th><th>Started</th><th>Status</th><th>Result</th></tr></thead>
        <tbody>{pg.rows.map((r: any, i: number) => (
          <tr key={i} style={{ cursor: "default" }}><td>{r.job}</td><td>{r.trigger}</td><td>{usDateTime(r.started_at)}</td><td>{r.status}</td><td className="small"><code>{JSON.stringify(r.result ?? {}).slice(0, 140)}</code></td></tr>
        ))}</tbody>
      </table>{j.data.recent.length === 0 && <Empty>No runs yet.</Empty>}{pg.pager}</div>
    </div>
  );
}

/* ---------------- AI ---------------- */
function AiUsage() {
  const u = useQuery({ queryKey: ["ai-usage"], queryFn: () => get("/admin/ai-usage") });
  if (u.isLoading) return <Loading />;
  return (
    <div className="stack">
      <div className="card pad">
        <h3>Model</h3>
        <p>Azure OpenAI deployment <b>{u.data.model}</b> · {u.data.configured ? <Pill kind="p-ok">Configured</Pill> : <Pill>Not configured</Pill>}</p>
        <p className="muted small">Guardrails: prompt-injection screening (rules + Azure Prompt Shields), data scrubbing of record text, prompt-leak detection, HTML allow-list, role-filtered tools and human confirmation for every change.</p>
      </div>
      <div className="card tablewrap"><table>
        <thead><tr><th>Feature</th><th>Requests (30 days)</th><th>Input tokens</th><th>Output tokens</th><th>Blocked</th></tr></thead>
        <tbody>{u.data.by_feature.map((r: any) => <tr key={r.feature} style={{ cursor: "default" }}><td>{r.feature}</td><td>{r.runs}</td><td>{r.prompt_tokens.toLocaleString()}</td><td>{r.completion_tokens.toLocaleString()}</td><td>{r.blocked}</td></tr>)}</tbody>
      </table>{u.data.by_feature.length === 0 && <Empty>No AI usage yet.</Empty>}</div>
      <div className="card">
        <div className="sec-h"><h3>Recently blocked messages</h3></div>
        <div className="list">{u.data.recent_blocks.map((b: any, i: number) => (
          <div className="item" key={i} style={{ cursor: "default" }}><div className="grow small">{b.reason}</div><span className="muted small">user {b.user_id} · {ago(b.at)}</span></div>
        ))}{u.data.recent_blocks.length === 0 && <Empty>Nothing blocked.</Empty>}</div>
      </div>
    </div>
  );
}

/* ---------------- audit ---------------- */
function Audit() {
  const [channel, setChannel] = useState("");
  const [offset, setOffset] = useState(0);
  const [limit, setLimit] = useState(25);
  const a = useQuery({ queryKey: ["audit", channel, limit, offset], queryFn: () => get(`/admin/audit${qs({ channel, limit, offset })}`) });
  return (
    <>
      <div className="toolbar chips">{[["", "All"], ["web", "Web"], ["assistant", "Assistant"], ["mcp", "MCP agents"], ["system", "System"]].map(([v, l]) => <button key={l} className={`chip${channel === v ? " on" : ""}`} onClick={() => { setChannel(v); setOffset(0); }}>{l}</button>)}</div>
      {a.isLoading ? <Loading /> : (
        <div className="card tablewrap"><table className="stack-t">
          <thead><tr><th>When</th><th>Who</th><th>Via</th><th>Action</th><th>Summary</th></tr></thead>
          <tbody>{a.data.items.map((r: any) => <tr key={r.id} style={{ cursor: "default" }}><td>{usDateTime(r.at)}</td><td>{r.actor}</td><td>{r.channel}</td><td>{r.action}</td><td className="small">{r.summary}</td></tr>)}</tbody>
        </table>
          <Pager total={a.data.total} limit={limit} offset={offset} onChange={setOffset} onLimit={(n) => { setLimit(n); setOffset(0); }} sizes={[25, 50, 100]} />
        </div>
      )}
    </>
  );
}
