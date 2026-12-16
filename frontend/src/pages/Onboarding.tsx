import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { get, patch, post } from "../api";
import { ago, usDate } from "../format";
import { useSession } from "../session";
import { Drawer, Empty, ErrorBox, Field, Loading, usePaged, useToast } from "../components/ui";

const CHECKS = ["Pending", "Scheduled", "Clear", "Failed"];
const CHECK_CLASS: Record<string, string> = { Clear: "p-ok", Scheduled: "p-info", Failed: "p-bad", Pending: "" };

export default function Onboarding() {
  const { can } = useSession();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const [status, setStatus] = useState("Pending");
  const [nudge, setNudge] = useState<any>(null);
  const [err, setErr] = useState<unknown>(null);
  const list = useQuery({ queryKey: ["onboarding", status], queryFn: () => get(`/onboarding?status=${encodeURIComponent(status)}`) });
  const pg = usePaged<any>(list.data?.items, 10, undefined, status);

  async function update(o: any, body: any, msg: string) {
    setErr(null);
    try {
      await patch(`/onboarding/${o.id}`, body);
      toast(msg);
      void qc.invalidateQueries();
    } catch (e) {
      setErr(e);
    }
  }

  return (
    <>
      <div className="pagehead">
        <div><h1>Onboarding</h1><p className="sub">New hires clearing background, medical and competency checks before day one.</p></div>
      </div>
      <div className="toolbar chips">
        {["Pending", "Clear", "Offer withdrew", "Ghosted", "Facility changed"].map((s) => <button key={s} className={`chip${status === s ? " on" : ""}`} onClick={() => setStatus(s)}>{s}</button>)}
      </div>
      <ErrorBox error={err ?? list.error} />
      {list.isLoading ? <Loading /> : (
        <div className="card tablewrap">
          <table className="stack-t">
            <thead><tr><th>New hire</th><th>Account</th><th>Start</th><th>Background</th><th>Medical</th><th>Competency</th><th>Last nudge</th><th></th></tr></thead>
            <tbody>{pg.rows.map((o: any) => (
              <tr key={o.id} style={{ cursor: "default" }}>
                <td><a href="#" onClick={(e) => { e.preventDefault(); nav(`/technicians/${o.technician.id}`); }}>{o.technician.name}</a><div className="muted small">{o.recruiter ?? ""}</div></td>
                <td>{o.account?.name ?? "—"}</td><td>{usDate(o.start_date)}</td>
                {(["background", "medical", "competency"] as const).map((k) => (
                  <td key={k}>
                    {can("ops.write") && status === "Pending" ? (
                      <select className={`input pill ${CHECK_CLASS[o[k]]}`} style={{ height: 30, width: 120 }} value={o[k]} aria-label={k}
                        onChange={(e) => void update(o, { [k]: e.target.value }, `${o.technician.name}: ${k} ${e.target.value.toLowerCase()}`)}>
                        {CHECKS.map((c) => <option key={c}>{c}</option>)}
                      </select>
                    ) : <span className={`pill ${CHECK_CLASS[o[k]]}`}>{o[k]}</span>}
                  </td>
                ))}
                <td className="small">{o.last_nudged_at ? ago(o.last_nudged_at) : "—"}</td>
                <td>
                  {status === "Pending" && (
                    <div className="row">
                      {can("notify.send") && <button className="btn sm" onClick={() => setNudge(o)}>Nudge</button>}
                      {can("ops.write") && (
                        <select className="input" style={{ height: 32, width: 130 }} value="" aria-label="Close out" onChange={(e) => e.target.value && void update(o, { status: e.target.value }, `Marked ${e.target.value}`)}>
                          <option value="">Close out…</option>{["Offer withdrew", "Ghosted", "Facility changed"].map((s) => <option key={s}>{s}</option>)}
                        </select>
                      )}
                    </div>
                  )}
                </td>
              </tr>
            ))}</tbody>
          </table>
          {list.data.items.length === 0 && <Empty>No one here.</Empty>}
          {pg.pager}
        </div>
      )}
      {nudge && <NudgeDrawer o={nudge} onClose={() => setNudge(null)} />}
    </>
  );
}

function NudgeDrawer({ o, onClose }: { o: any; onClose: () => void }) {
  const { config } = useSession();
  const draft = useQuery({ queryKey: ["nudge", o.id], queryFn: () => get(`/onboarding/${o.id}/nudge`) });
  const [subject, setSubject] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const toast = useToast();
  const qc = useQueryClient();
  const d = draft.data;
  return (
    <Drawer title={`Nudge ${o.technician.name}`} sub={d ? `To: ${d.to.join(", ") || "no email on file"}` : undefined} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn pri" disabled={!d?.to.length}
        onClick={() => post(`/onboarding/${o.id}/nudge`, { subject: subject ?? d.subject, message: message ?? d.message }).then((r) => { toast(r.email_enabled ? "Reminder sent" : "Reminder saved (e-mail is switched off)"); void qc.invalidateQueries(); onClose(); }, setErr)}>Send</button></>}>
      {draft.isLoading ? <Loading /> : d && (
        <div className="stack">
          {!config.email_enabled && <div className="banner warn small">This environment has e-mail switched off (EMAIL_ENABLED=false). The message is saved, but not sent.</div>}
          <Field label="Subject"><input className="input" value={subject ?? d.subject} onChange={(e) => setSubject(e.target.value)} /></Field>
          <Field label="Message"><textarea className="input" rows={10} value={message ?? d.message} onChange={(e) => setMessage(e.target.value)} /></Field>
        </div>
      )}
      <ErrorBox error={err ?? draft.error} />
    </Drawer>
  );
}
