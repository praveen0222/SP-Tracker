import { useState, type FormEvent } from "react";
import { signInLocal, signInMicrosoft, type AuthConfig } from "../auth";

export default function Login({ config, error }: { config: AuthConfig; error?: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(error ?? null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await signInLocal(email, password);
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <div className="art">
        <img src="/steris-logo-dark.svg" alt="STERIS" style={{ height: 28, width: "auto", alignSelf: "flex-start" }} />
        <div>
          <h1>Every tray ready. Every shift covered.</h1>
          <p>Place, renew and support sterile processing technicians across every hospital you serve, all in one place.</p>
        </div>
        <p className="small" style={{ opacity: 0.7 }}>{config.app_name}</p>
      </div>
      <div className="frm">
        <div className="box stack">
          <img className="logo logo-light" src="/steris-logo.svg" alt="STERIS" />
          <img className="logo logo-dark" src="/steris-logo-dark.svg" alt="STERIS" />
          <h1>Welcome back</h1>
          <p className="muted">Sign in to continue to {config.app_name}.</p>
          {err && <div className="banner bad" role="alert">{err}</div>}
          {config.mode === "entra" ? (
            <button className="btn pri" style={{ width: "100%", justifyContent: "center" }} onClick={() => void signInMicrosoft()}>
              Sign in with Microsoft
            </button>
          ) : (
            <form className="stack" onSubmit={submit}>
              <div className="field">
                <label htmlFor="em">Work email</label>
                <input id="em" className="input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="pw">Password</label>
                <input id="pw" className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
              </div>
              <button className="btn pri" style={{ width: "100%", justifyContent: "center" }} disabled={busy}>
                {busy ? "Signing in…" : "Sign in"}
              </button>
              <p className="muted small">Local sign-in is for development. Production uses Microsoft single sign-on.</p>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
