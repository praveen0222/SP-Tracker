/** US formatting helpers. Dates from the API are ISO (YYYY-MM-DD); shown as MM/DD/YYYY. */
export function usDate(iso?: string | null): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  return `${m}/${d}/${y}`;
}

export function usDateTime(iso?: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-US", { month: "2-digit", day: "2-digit", year: "numeric", hour: "numeric", minute: "2-digit" });
}

export function ago(iso?: string | null): string {
  if (!iso) return "—";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 172800) return "yesterday";
  return `${Math.floor(s / 86400)} days ago`;
}

export const money = (v?: number | null) => (v == null ? "—" : v.toLocaleString("en-US", { style: "currency", currency: "USD" }));
export const initials = (n: string) => n.split(/\s+/).map((x) => x[0]).slice(0, 2).join("").toUpperCase();
export const todayIso = () => new Date().toLocaleDateString("en-CA");
export const addDaysIso = (n: number) => {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return d.toLocaleDateString("en-CA");
};

export const SEVERITY: Record<string, [string, string]> = {
  critical: ["Critical", "p-bad"],
  urgent: ["Urgent", "p-warn"],
  warning: ["Heads up", "p-info"],
  past_end: ["Past end", "p-warn"],
};

export const STATUS_PILL: Record<string, string> = {
  Inbound: "p-info", "On Site": "p-ok", Outgoing: "p-warn", Completed: "", Terminated: "p-bad",
  Active: "p-ok", Prospect: "p-info", Open: "p-info", Filled: "p-ok", Cancelled: "",
  Pending: "", Scheduled: "p-info", Clear: "p-ok", Failed: "p-bad", Complete: "p-ok", Expired: "p-bad", Waived: "",
};

export const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;
export const DAY_SHORT: Record<string, string> = { Mon: "M", Tue: "T", Wed: "W", Thu: "Th", Fri: "F", Sat: "Sa", Sun: "Su" };
export const US_STATES = "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR".split(" ");
