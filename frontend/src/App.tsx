import { useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, get } from "./api";
import { LOGIN_ERRORS, loadAuthConfig, onAuthChange, setCsrf, takeEndedReason, type AuthConfig } from "./auth";
import { Loading } from "./components/ui";
import Shell from "./components/Shell";
import { SessionProvider, type Me } from "./session";
import Login from "./pages/Login";
import Home from "./pages/Home";
import Technicians from "./pages/Technicians";
import Placements from "./pages/Placements";
import Renewals from "./pages/Renewals";
import Accounts from "./pages/Accounts";
import Requisitions from "./pages/Requisitions";
import Recruitment from "./pages/Recruitment";
import Onboarding from "./pages/Onboarding";
import DaysOff from "./pages/DaysOff";
import Reports from "./pages/Reports";
import Admin from "./pages/Admin";
import AssistantPage from "./pages/AssistantPage";

export default function App() {
  const qc = useQueryClient();
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [tick, setTick] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(() => {
    // Error from a failed Microsoft sign-in (?login_error=…); removed from the address bar straight away.
    const code = new URLSearchParams(window.location.search).get("login_error");
    if (code) window.history.replaceState(null, "", window.location.pathname);
    return code ? LOGIN_ERRORS[code] ?? LOGIN_ERRORS.microsoft : null;
  });

  useEffect(() => {
    loadAuthConfig().then(setConfig, () => setErr("The service is unreachable. Please try again shortly."));
    return onAuthChange(() => {
      qc.clear(); // nothing from the previous session stays in memory
      setNotice(takeEndedReason());
      setTick((t) => t + 1);
    });
  }, [qc]);

  // The server decides whether we are signed in (the session cookie is invisible to this code).
  const me = useQuery({ queryKey: ["me", tick], queryFn: () => get<Me>("/me"), enabled: !!config, retry: false, staleTime: Infinity });
  useEffect(() => setCsrf(me.data?.csrf_token ?? null), [me.data]);

  if (err) return <div className="empty">{err}</div>;
  if (!config || me.isLoading) return <Loading label="Loading…" />;
  if (!me.data) {
    const e = me.error as ApiError | null;
    return <Login config={config} error={e && e.status !== 401 ? e.message : notice ?? undefined} />;
  }

  return (
    <SessionProvider me={me.data} config={config}>
      <Shell>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/technicians" element={<Technicians />} />
          <Route path="/technicians/:id" element={<Technicians />} />
          <Route path="/placements" element={<Placements />} />
          <Route path="/placements/:id" element={<Placements />} />
          <Route path="/renewals" element={<Renewals />} />
          <Route path="/accounts" element={<Accounts />} />
          <Route path="/accounts/:id" element={<Accounts />} />
          <Route path="/requisitions" element={<Requisitions />} />
          <Route path="/requisitions/:id" element={<Requisitions />} />
          <Route path="/recruitment" element={<Recruitment />} />
          <Route path="/onboarding" element={<Onboarding />} />
          <Route path="/days-off" element={<DaysOff />} />
          <Route path="/reports" element={<Reports />} />
          <Route path="/admin" element={<Admin />} />
          <Route path="/admin/:tab" element={<Admin />} />
          <Route path="/assistant" element={<AssistantPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Shell>
    </SessionProvider>
  );
}
