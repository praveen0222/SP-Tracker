import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { get } from "../api";
import { useSession } from "../session";
import { DaysLeft, ErrorBox, Loading, StatusPill } from "../components/ui";
import { usDate } from "../format";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export default function Home() {
  const { me } = useSession();
  const nav = useNavigate();
  const d = useQuery({ queryKey: ["dashboard"], queryFn: () => get("/dashboard") });
  const soon = useQuery({ queryKey: ["placements", "soon"], queryFn: () => get("/placements?ends_within_days=50&limit=8") });
  const onb = useQuery({ queryKey: ["onboarding", "home"], queryFn: () => get("/onboarding") });

  if (d.isLoading) return <Loading />;
  if (d.error) return <ErrorBox error={d.error} />;
  const x = d.data;
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  const max = Math.max(1, ...x.ending_by_month.map((m: any) => m.count));
  const needs = x.expiring.critical + x.expiring.past_end;

  return (
    <>
      <section className="hero">
        <div>
          <h1>{greet}, {me.name.split(" ")[0]}</h1>
          <p style={{ opacity: 0.9, marginTop: 6 }}>
            {needs ? `${needs} contract${needs === 1 ? "" : "s"} need attention today. Everything else is on track.` : "Everything is on track today. Nice work."}
          </p>
        </div>
        <div className="big">
          <div><b>{x.on_site}</b>on site</div>
          <div><b>{x.hospitals}</b>hospitals</div>
          <div><b>{x.fill_rate ?? "—"}{x.fill_rate != null && "%"}</b>fill rate</div>
        </div>
      </section>

      <div className="kpi4" style={{ marginBottom: 16 }}>
        {[
          ["Critical (≤ " + x.thresholds.critical + " days)", x.expiring.critical, "/placements?severity=critical", "down"],
          ["Urgent (≤ " + x.thresholds.urgent + " days)", x.expiring.urgent, "/placements?severity=urgent", ""],
          ["Past end – review", x.expiring.past_end, "/placements?severity=past_end", ""],
          ["Open slots", x.open_slots, "/requisitions", ""],
          ["Inbound", x.inbound, "/placements?status=Inbound", "up"],
          ["Onboarding", x.onboarding, "/onboarding", ""],
          ["Unassigned technicians", x.unassigned, "/technicians?placement=unassigned", ""],
          ["Open requisitions", x.open_requisitions, "/requisitions", ""],
        ].map(([l, v, to]) => (
          <div key={l as string} className="card kpi" role="link" tabIndex={0} onClick={() => nav(to as string)} onKeyDown={(e) => e.key === "Enter" && nav(to as string)}>
            <div className="l">{l}</div>
            <div className="v">{v as number}</div>
          </div>
        ))}
      </div>

      <div className="split">
        <div className="card">
          <div className="sec-h"><h2>Ending soon</h2><a className="act small" onClick={() => nav("/placements?ends=50")}>See all</a></div>
          {soon.isLoading ? <Loading /> : (
            <div className="tablewrap">
              <table className="stack-t">
                <thead><tr><th>Technician</th><th>Account</th><th>Ends</th><th>Renewal</th></tr></thead>
                <tbody>
                  {soon.data.items.map((p: any) => (
                    <tr key={p.id} onClick={() => nav(`/placements/${p.id}`)}>
                      <td>{p.technician.name}</td><td>{p.account.name}</td>
                      <td title={usDate(p.end_date)}><DaysLeft days={p.days_left} severity={p.severity} /></td>
                      <td>{p.renewal_stage ? <StatusPill s={p.renewal_stage} /> : <span className="muted">—</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {soon.data.items.length === 0 && <p className="empty">No contracts end in the next 50 days.</p>}
            </div>
          )}
        </div>
        <div className="stack">
          <div className="card pad">
            <h2>Contracts ending by month</h2>
            <div className="chart" aria-label="Contracts ending by month">
              {x.ending_by_month.map((m: any) => (
                <div className="b" key={m.month}>
                  <em>{m.count}</em>
                  <span style={{ height: `${(m.count / max) * 100}%` }} />
                  {MONTHS[Number(m.month.slice(5)) - 1]}
                </div>
              ))}
              {x.ending_by_month.length === 0 && <p className="muted">Nothing scheduled.</p>}
            </div>
          </div>
          <div className="card">
            <div className="sec-h"><h2>New hires in onboarding</h2><a className="act small" onClick={() => nav("/onboarding")}>Open</a></div>
            <div className="list">
              {(onb.data?.items ?? []).slice(0, 5).map((o: any) => (
                <div key={o.id} className="item" onClick={() => nav("/onboarding")}>
                  <div className="grow">{o.technician.name}<div className="muted small">{o.account?.name ?? "—"} · starts {usDate(o.start_date)}</div></div>
                  <span className={`pill ${o.checks_clear === 3 ? "p-ok" : ""}`}>{o.checks_clear}/3 clear</span>
                </div>
              ))}
              {(onb.data?.items ?? []).length === 0 && <p className="empty">No one in onboarding.</p>}
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
