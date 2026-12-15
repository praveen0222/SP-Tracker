import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { get } from "../api";
import { signOut } from "../auth";
import { initials, usDate } from "../format";
import { useSession } from "../session";
import AssistantPanel from "./Assistant";
import { Drawer, Icon, Pill } from "./ui";

const NAV: [string, [string, string, string][]][] = [
  ["Overview", [["/", "Home", "home"]]],
  ["Workforce", [["/technicians", "Technicians", "tech"], ["/placements", "Placements", "place"], ["/renewals", "Renewals", "renew"], ["/days-off", "Days off", "rdo"]]],
  ["Customers", [["/accounts", "Accounts", "acct"]]],
  ["Pipeline", [["/requisitions", "Requisitions", "req"], ["/recruitment", "Recruitment", "rec"], ["/onboarding", "Onboarding", "onb"]]],
  ["Insights", [["/reports", "Reports", "rep"]]],
];

function setTheme(t: string) {
  localStorage.setItem("spt-theme", t);
  document.documentElement.dataset.theme = t;
}

export default function Shell({ children }: { children: ReactNode }) {
  const { me, can, config } = useSession();
  const [menu, setMenu] = useState(false);
  const [bell, setBell] = useState(false);
  const [chat, setChat] = useState(false);
  const [theme, setThemeState] = useState(document.documentElement.dataset.theme ?? "light");
  const loc = useLocation();
  const nav = useNavigate();
  const dash = useQuery({ queryKey: ["dashboard"], queryFn: () => get("/dashboard") });
  const alerts = useQuery({ queryKey: ["alerts"], queryFn: () => get("/alerts"), enabled: bell });
  useEffect(() => {
    setMenu(false);
  }, [loc.pathname]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && config.ai_enabled && can("assistant.use")) {
        e.preventDefault();
        setChat(true);
      }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [config.ai_enabled, can]);

  const renewalsHot = dash.data ? dash.data.expiring.critical + dash.data.expiring.past_end : 0;
  const aiOn = config.ai_enabled && can("assistant.use");
  return (
    <div className="app">
      <header className="top">
        <button className="iconbtn menu-btn" aria-label="Menu" onClick={() => setMenu(!menu)}><Icon name="menu" /></button>
        <Link to="/" aria-label="Home">
          <img className="logo logo-light" src="/steris-logo.svg" alt="STERIS" />
          <img className="logo logo-dark" src="/steris-logo-dark.svg" alt="STERIS" />
        </Link>
        <span className="product">SP Traveler Tracker</span>
        {aiOn ? (
          <div className="search" role="button" tabIndex={0} onClick={() => setChat(true)} onKeyDown={(e) => e.key === "Enter" && setChat(true)}>
            <Icon name="spark" /> <span className="lbl">Ask or do anything… "who ends this month at Riverside?"</span>
            <kbd>Ctrl K</kbd>
          </div>
        ) : <div style={{ marginLeft: "auto" }} />}
        <button className="iconbtn" aria-label="Alerts" onClick={() => setBell(true)}>
          <Icon name="bell" />
          {dash.data?.open_alerts ? <span className="dot">{dash.data.open_alerts}</span> : null}
        </button>
        <button className="iconbtn" aria-label="Toggle theme" onClick={() => { const t = theme === "dark" ? "light" : "dark"; setTheme(t); setThemeState(t); }}>
          <Icon name={theme === "dark" ? "sun" : "moon"} />
        </button>
        <div className="avatar" title={`${me.name} (${me.role})`}>{initials(me.name)}</div>
      </header>
      <nav className={`side${menu ? " open" : ""}`} id="side" aria-label="Main">
        {NAV.map(([grp, items]) => (
          <div key={grp}>
            <div className="navgrp">{grp}</div>
            {items.map(([to, label, icon]) => (
              <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => (isActive ? "on" : "")}>
                <Icon name={icon} /> {label}
                {to === "/renewals" && renewalsHot > 0 && <span className="count">{renewalsHot}</span>}
              </NavLink>
            ))}
          </div>
        ))}
        <div className="navgrp">Settings</div>
        {can("admin") && <NavLink to="/admin" className={({ isActive }) => (isActive ? "on" : "")}><Icon name="adm" /> Admin</NavLink>}
        {aiOn && <NavLink to="/assistant" className={({ isActive }) => (isActive ? "on" : "")}><Icon name="spark" /> Assistant</NavLink>}
        <a href="#" onClick={(e) => { e.preventDefault(); void signOut(); }}><Icon name="out" /> Sign out</a>
        <p className="muted small" style={{ padding: "12px 10px" }}>{me.name}<br />{me.role}</p>
      </nav>
      <main id="main">{children}</main>
      {aiOn && !chat && loc.pathname !== "/assistant" && (
        <button className="fab" onClick={() => setChat(true)}><Icon name="spark" /> Assistant</button>
      )}
      {chat && (
        <Drawer title="Assistant" sub="Answers from live data. Changes always wait for your confirmation." onClose={() => setChat(false)} wide>
          <AssistantPanel page={loc.pathname} />
        </Drawer>
      )}
      {bell && (
        <Drawer title="Alerts" sub="Open items that need attention" onClose={() => setBell(false)}>
          {alerts.isLoading ? <p className="muted">Loading…</p> : (
            <div className="list card">
              {(alerts.data?.items ?? []).length === 0 && <p className="empty">You're all caught up.</p>}
              {(alerts.data?.items ?? []).map((a: any) => (
                <div className="item" key={a.id} onClick={() => { setBell(false); nav(a.entity_type === "placement" ? `/placements/${a.entity_id}` : `/technicians/${a.entity_id}`); }}>
                  <Pill kind={a.severity === "critical" ? "p-bad" : a.severity === "urgent" ? "p-warn" : "p-info"}>{a.severity}</Pill>
                  <div className="grow">{a.title}</div>
                  <span className="muted small">{usDate(a.due_on)}</span>
                </div>
              ))}
            </div>
          )}
        </Drawer>
      )}
    </div>
  );
}
