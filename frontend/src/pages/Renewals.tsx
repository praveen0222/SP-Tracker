import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { get, post } from "../api";
import { usDate } from "../format";
import { useSession } from "../session";
import { DaysLeft, ErrorBox, Loading, Pill, useToast } from "../components/ui";
import { PlacementDrawer, STAGES } from "./Placements";

const NEXT_STAGE: Record<string, string> = { Due: "Asked Customer", "Asked Customer": "Customer approved" };

export default function Renewals() {
  const { can } = useSession();
  const qc = useQueryClient();
  const toast = useToast();
  const [open, setOpen] = useState<number | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const board = useQuery({ queryKey: ["renewals"], queryFn: () => get("/renewals") });

  async function advance(p: any, stage: string) {
    setErr(null);
    try {
      await post(`/placements/${p.id}/renewal`, { stage });
      toast(`${p.technician.name}: ${stage}`);
      void qc.invalidateQueries();
    } catch (e) {
      setErr(e);
    }
  }

  return (
    <>
      <div className="pagehead">
        <div><h1>Renewals</h1><p className="sub">Contracts in their renewal window, from first ask to signed extension.</p></div>
      </div>
      <ErrorBox error={err ?? board.error} />
      {board.isLoading ? <Loading /> : (
        <div className="kanban">
          {board.data.columns.map((c: any) => (
            <div className="col" key={c.stage}>
              <h3>{c.stage}<Pill>{c.items.length}</Pill></h3>
              {c.items.map((p: any) => (
                <div className="kcard" key={p.id} onClick={() => setOpen(p.id)} style={{ cursor: "pointer" }}>
                  <div className="nm">{p.technician.name}</div>
                  <div className="muted small">{p.account.name}</div>
                  <div className="row between" style={{ marginTop: 8 }}>
                    <span className="small">Ends {usDate(p.end_date)}</span>
                    <DaysLeft days={p.days_left} severity={p.severity} />
                  </div>
                  {can("renewal.decide") && NEXT_STAGE[c.stage] && (
                    <button className="btn sm" style={{ marginTop: 8, width: "100%", justifyContent: "center" }}
                      onClick={(e) => { e.stopPropagation(); void advance(p, NEXT_STAGE[c.stage]); }}>
                      Move to {NEXT_STAGE[c.stage]}
                    </button>
                  )}
                </div>
              ))}
              {c.items.length === 0 && <p className="muted small" style={{ padding: 6 }}>Nothing here.</p>}
            </div>
          ))}
        </div>
      )}
      <p className="muted small" style={{ marginTop: 12 }}>
        Stages: {STAGES.join(" → ")}. Open a card to record a signed extension (new end date) or a declined renewal.
      </p>
      {open && <PlacementDrawer id={open} onClose={() => setOpen(null)} />}
    </>
  );
}
