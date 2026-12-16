import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { del, get, post, qs } from "../api";
import { addDaysIso, todayIso, usDate } from "../format";
import { useSession } from "../session";
import { Drawer, Empty, ErrorBox, Field, Icon, Loading, usePaged, useToast } from "../components/ui";

export default function DaysOff() {
  const { can } = useSession();
  const qc = useQueryClient();
  const [start, setStart] = useState(todayIso());
  const [end, setEnd] = useState(addDaysIso(30));
  const [adding, setAdding] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const list = useQuery({ queryKey: ["rdo", start, end], queryFn: () => get(`/rdo${qs({ start, end, limit: 200 })}`) });
  const pg = usePaged<any>(list.data?.items, 10, undefined, `${start}|${end}`);
  return (
    <>
      <div className="pagehead">
        <div><h1>Days off</h1><p className="sub">Requested days off for technicians on assignment.</p></div>
        <div className="actions">{can("ops.write") && <button className="btn pri" onClick={() => setAdding(true)}><Icon name="plus" /> Log days off</button>}</div>
      </div>
      <div className="toolbar">
        <Field label="From"><input className="input" type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="To"><input className="input" type="date" value={end} min={start} onChange={(e) => setEnd(e.target.value)} /></Field>
      </div>
      <ErrorBox error={err ?? list.error} />
      {list.isLoading ? <Loading /> : (
        <div className="card tablewrap">
          <table className="stack-t">
            <thead><tr><th>Technician</th><th>Account</th><th>From</th><th>To</th><th>Days</th><th>Reason</th><th></th></tr></thead>
            <tbody>{pg.rows.map((e: any) => (
              <tr key={e.id} style={{ cursor: "default" }}>
                <td>{e.technician.name}</td><td>{e.account ?? "—"}</td><td>{usDate(e.start_date)}</td><td>{usDate(e.end_date)}</td><td>{e.days}</td><td>{e.reason ?? "—"}</td>
                <td>{can("ops.write") && <button className="btn ghost sm" onClick={() => del(`/rdo/${e.id}`).then(() => qc.invalidateQueries({ queryKey: ["rdo"] }), setErr)}>Remove</button>}</td>
              </tr>
            ))}</tbody>
          </table>
          {list.data.items.length === 0 && <Empty>No days off in this range.</Empty>}
          {pg.pager}
        </div>
      )}
      {adding && <LogDaysOff onClose={() => setAdding(false)} />}
    </>
  );
}

function LogDaysOff({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const techs = useQuery({ queryKey: ["technicians", "placed"], queryFn: () => get("/technicians?placement=placed&limit=200") });
  const [f, setF] = useState({ technician_id: "", start_date: todayIso(), end_date: todayIso(), reason: "" });
  const [err, setErr] = useState<unknown>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      await post("/rdo", { ...f, technician_id: Number(f.technician_id), reason: f.reason || null });
      toast("Days off logged");
      void qc.invalidateQueries({ queryKey: ["rdo"] });
      onClose();
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <Drawer title="Log days off" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn pri" form="rdo">Save</button></>}>
      <form id="rdo" className="form" onSubmit={submit}>
        <Field label="Technician" full>
          <select className="input" required value={f.technician_id} onChange={(e) => setF({ ...f, technician_id: e.target.value })}>
            <option value="">Choose a technician</option>{(techs.data?.items ?? []).map((t: any) => <option key={t.id} value={t.id}>{t.full_name} · {t.current_placement?.account.name}</option>)}
          </select>
        </Field>
        <Field label="First day"><input className="input" type="date" required value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value, end_date: e.target.value > f.end_date ? e.target.value : f.end_date })} /></Field>
        <Field label="Last day"><input className="input" type="date" required min={f.start_date} value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} /></Field>
        <Field label="Reason" full><input className="input" maxLength={200} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>
        <div className="full"><ErrorBox error={err} /></div>
      </form>
    </Drawer>
  );
}
