import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { get, qs } from "../api";
import { addDaysIso, todayIso, usDate } from "../format";
import { ErrorBox, Field, Loading, usePaged } from "../components/ui";

export default function Reports() {
  const [start, setStart] = useState(addDaysIso(-30));
  const [end, setEnd] = useState(todayIso());
  const biz = useQuery({ queryKey: ["report-business"], queryFn: () => get("/reports/business") });
  const act = useQuery({ queryKey: ["report-activity", start, end], queryFn: () => get(`/reports/activity${qs({ start, end })}`) });
  const team = usePaged<any>(act.data?.by_user, 10, undefined, `${start}|${end}`);
  const maxDir = Math.max(1, ...(biz.data?.by_director ?? []).map((d: any) => d.on_site));
  return (
    <>
      <div className="pagehead"><div><h1>Reports</h1><p className="sub">How the business is doing and what the team has been working on.</p></div></div>
      <ErrorBox error={biz.error ?? act.error} />
      {biz.isLoading ? <Loading /> : biz.data && (
        <div className="grid g4" style={{ marginBottom: 16 }}>
          <div className="card kpi"><div className="l">On site</div><div className="v">{biz.data.on_site}</div></div>
          <div className="card kpi"><div className="l">Fill rate</div><div className="v">{biz.data.fill_rate ?? "—"}%</div></div>
          <div className="card kpi"><div className="l">Open slots</div><div className="v">{biz.data.open_slots}</div></div>
          <div className="card kpi"><div className="l">Placed technicians</div><div className="v">{biz.data.placed_technicians}</div></div>
        </div>
      )}
      <div className="split">
        <div className="card pad">
          <h2>Activity</h2>
          <div className="toolbar" style={{ marginTop: 10 }}>
            <Field label="From"><input className="input" type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
            <Field label="To"><input className="input" type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
          </div>
          {act.isLoading ? <Loading /> : act.data && (
            <>
              <p className="muted small">{usDate(act.data.start)} – {usDate(act.data.end)}</p>
              <div className="grid g3" style={{ margin: "12px 0" }}>
                <div className="card kpi"><div className="l">Placements started</div><div className="v">{act.data.placements_started}</div></div>
                <div className="card kpi"><div className="l">Placements ended</div><div className="v">{act.data.placements_ended}</div></div>
                <div className="card kpi"><div className="l">Requisitions opened</div><div className="v">{act.data.requisitions_created}</div></div>
              </div>
              <table><thead><tr><th>Team member</th><th>Changes</th></tr></thead>
                <tbody>{team.rows.map((u: any) => <tr key={u.user} style={{ cursor: "default" }}><td>{u.user}</td><td>{u.count}</td></tr>)}</tbody>
              </table>
              {team.pager}
            </>
          )}
        </div>
        <div className="card pad">
          <h2>On site by director</h2>
          <div className="stack" style={{ marginTop: 12 }}>
            {(biz.data?.by_director ?? []).map((d: any) => (
              <div key={d.director}>
                <div className="row between small"><span>{d.director}</span><b>{d.on_site}</b></div>
                <div className="bar"><span style={{ width: `${(100 * d.on_site) / maxDir}%` }} /></div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}
