import { useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { get } from "./api";
import { isSignedIn, loadAuthConfig, onAuthChange, type AuthConfig } from "./auth";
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
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [signedIn, setSignedIn] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    loadAuthConfig()
      .then((c) => {
        setConfig(c);
        setSignedIn(isSignedIn());
      })
      .catch(() => setErr("The service is unreachable. Please try again shortly."));
    return onAuthChange(() => setSignedIn(isSignedIn()));
  }, []);

  const me = useQuery({ queryKey: ["me", signedIn], queryFn: () => get<Me>("/me"), enabled: signedIn });

  if (err) return <div className="empty">{err}</div>;
  if (!config) return <Loading />;
  if (!signedIn) return <Login config={config} />;
  if (me.isLoading) return <Loading label="Signing you in…" />;
  if (me.error || !me.data)
    return <Login config={config} error={(me.error as Error)?.message ?? "Your account does not have access."} />;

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
