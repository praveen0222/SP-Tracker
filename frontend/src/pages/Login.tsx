import { useState, type FormEvent, type KeyboardEvent } from "react";
import { signInLocal, signInMicrosoft, type AuthConfig } from "../auth";

const GOALS: [string, string, string][] = [
  ["calendar", "Placements and renewals", "See every contract's end date and renew before coverage runs out."],
  ["shield", "Credentials and onboarding", "Certifications, checks and start dates, tracked in one place."],
  ["hospital", "Coverage at every hospital", "Know which accounts need people and who is ready to go."],
];

function GoalIcon({ name }: { name: string }) {
  const p = { fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
      {name === "calendar" && <><rect x="3.5" y="5" width="17" height="15" rx="2.5" {...p} /><path d="M3.5 10h17M8 3v4M16 3v4" {...p} /><path d="m9 15 2 2 4-4" {...p} /></>}
      {name === "shield" && <><path d="M12 3 5 6v5c0 4.5 3 8.3 7 10 4-1.7 7-5.5 7-10V6l-7-3Z" {...p} /><path d="m9 12 2 2 4-4" {...p} /></>}
      {name === "hospital" && <><path d="M4 21V8l8-4 8 4v13M4 21h16M10 21v-4h4v4" {...p} /><path d="M12 8v5M9.5 10.5h5" {...p} /></>}
    </svg>
  );
}

/** Animated illustration: a technician, their credentials and the hospital they cover, linked by live paths.
 * Pure SVG + CSS (no GIF), so it is sharp at any size, follows the light/dark theme and stops for people
 * who ask for reduced motion. */
function HeroArt() {
  return (
    <svg className="hero-art" viewBox="0 0 520 330" role="img" aria-label="A technician, their credentials and the hospital they cover, connected">
      <defs>
        <linearGradient id="lg-ring" x1="0" x2="1" y1="0" y2="1"><stop offset="0" stopColor="#6390C6" /><stop offset="1" stopColor="#009E73" /></linearGradient>
        <filter id="lg-glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3" /></filter>
      </defs>
      {/* soft background halos */}
      <circle className="lg-halo" cx="90" cy="70" r="70" />
      <circle className="lg-halo lg-d2" cx="430" cy="250" r="90" />

      {/* links */}
      <path id="lg-p1" className="lg-link" d="M170 92 C 240 92, 240 70, 300 70" />
      <path id="lg-p2" className="lg-link" d="M110 140 C 110 200, 140 245, 178 250" />
      <path id="lg-p3" className="lg-link" d="M398 250 C 440 250, 430 180, 410 145" />
      {["lg-p1", "lg-p2", "lg-p3"].map((id, i) => (
        <g key={id}>
          <circle r="7" className="lg-pulse-glow" filter="url(#lg-glow)"><animateMotion dur="3.2s" begin={`${i * 1.05}s`} repeatCount="indefinite"><mpath href={`#${id}`} /></animateMotion></circle>
          <circle r="3.5" className="lg-pulse"><animateMotion dur="3.2s" begin={`${i * 1.05}s`} repeatCount="indefinite"><mpath href={`#${id}`} /></animateMotion></circle>
        </g>
      ))}

      {/* technician card */}
      <g className="lg-float">
        <rect className="lg-card" x="20" y="40" width="150" height="100" rx="14" />
        <circle className="lg-avatar" cx="52" cy="74" r="16" />
        <circle className="lg-avatar-ink" cx="52" cy="69" r="6" />
        <path className="lg-avatar-ink" d="M41 84c2-6 6-8 11-8s9 2 11 8" />
        <rect className="lg-bar" x="76" y="64" width="76" height="8" rx="4" />
        <rect className="lg-bar lg-soft" x="76" y="78" width="52" height="7" rx="3.5" />
        <rect className="lg-pill-ok" x="34" y="106" width="62" height="20" rx="10" />
        <circle className="lg-dot-ok" cx="46" cy="116" r="3.5" />
        <text className="lg-pill-text" x="55" y="120">Active</text>
        <text className="lg-cap" x="108" y="120">CRCST</text>
      </g>

      {/* hospital card with renewal countdown */}
      <g className="lg-float lg-d1">
        <rect className="lg-card" x="300" y="18" width="200" height="126" rx="14" />
        <g transform="translate(318 36)">
          <rect className="lg-building" x="0" y="10" width="40" height="44" rx="4" />
          <path className="lg-cross" d="M20 20v16M12 28h16" />
          <rect className="lg-window" x="6" y="42" width="8" height="8" rx="1.5" /><rect className="lg-window" x="26" y="42" width="8" height="8" rx="1.5" />
        </g>
        <rect className="lg-bar" x="318" y="102" width="92" height="8" rx="4" />
        <rect className="lg-bar lg-soft" x="318" y="116" width="64" height="7" rx="3.5" />
        <g transform="translate(450 70)">
          <circle className="lg-ring-bg" r="30" />
          <circle className="lg-ring" r="30" stroke="url(#lg-ring)" transform="rotate(-90)" />
          <text className="lg-ring-num" y="4" textAnchor="middle">21</text>
          <text className="lg-cap" y="17" textAnchor="middle">days</text>
        </g>
      </g>

      {/* credentials checklist */}
      <g className="lg-float lg-d2">
        <rect className="lg-card" x="178" y="196" width="220" height="118" rx="14" />
        {[0, 1, 2].map((i) => (
          <g key={i} transform={`translate(196 ${216 + i * 30})`}>
            <circle className={`lg-check-bg lg-c${i}`} cx="10" cy="8" r="10" />
            <path className={`lg-check lg-c${i}`} d="M5 8.5l3.2 3.2L15 5" />
            <rect className="lg-bar lg-soft" x="30" y="2" width="150" height="12" rx="6" />
            <rect className={`lg-fill lg-c${i}`} x="30" y="2" width="150" height="12" rx="6" />
          </g>
        ))}
      </g>

      {/* sparkles */}
      {[[250, 30], [470, 175], [40, 250], [215, 160]].map(([x, y], i) => (
        <path key={i} className={`lg-spark lg-s${i}`} d={`M${x} ${y - 6}l1.6 4.4 4.4 1.6-4.4 1.6-1.6 4.4-1.6-4.4-4.4-1.6 4.4-1.6z`} />
      ))}
    </svg>
  );
}

export default function Login({ config, error }: { config: AuthConfig; error?: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [caps, setCaps] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(error ?? null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await signInLocal(email.trim(), password);
      setPassword("");
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const capsCheck = (e: KeyboardEvent<HTMLInputElement>) => setCaps(e.getModifierState?.("CapsLock") ?? false);

  return (
    <div className="login">
      <section className="art">
        <img src="/steris-logo-white.svg" alt="STERIS" className="art-logo" />
        <div className="art-main">
          <div className="art-kicker">{config.app_name}</div>
          <h1>Every tray ready.<br />Every shift covered.</h1>
          <p>Place, renew and support sterile processing technicians across every hospital we serve, in one place.</p>
          <HeroArt />
          <ul className="goals">
            {GOALS.map(([icon, title, text]) => (
              <li key={title}><span className="goal-ic"><GoalIcon name={icon} /></span><div><b>{title}</b><span>{text}</span></div></li>
            ))}
          </ul>
        </div>
        <p className="art-foot">© STERIS · For authorized staff only. Activity is recorded.</p>
      </section>

      <section className="frm">
        <div className="box">
          <img className="logo logo-light" src="/steris-logo.svg" alt="STERIS" />
          <img className="logo logo-dark" src="/steris-logo-dark.svg" alt="STERIS" />
          <h2 className="welcome">Welcome back</h2>
          <p className="muted">Sign in to continue to {config.app_name}.</p>
          {err && <div className="banner bad" role="alert">{err}</div>}

          {config.mode === "entra" ? (
            <button className="btn ms-btn" onClick={() => signInMicrosoft()}>
              <svg width="18" height="18" viewBox="0 0 21 21" aria-hidden="true"><rect width="10" height="10" fill="#f25022" /><rect x="11" width="10" height="10" fill="#7fba00" /><rect y="11" width="10" height="10" fill="#00a4ef" /><rect x="11" y="11" width="10" height="10" fill="#ffb900" /></svg>
              Sign in with Microsoft
            </button>
          ) : (
            <form className="stack" onSubmit={submit} autoComplete="on">
              <div className="field">
                <label htmlFor="em">Work email</label>
                <input id="em" className="input" type="email" autoComplete="username" required autoFocus maxLength={255} value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="pw">Password</label>
                <div className="pw-wrap">
                  <input id="pw" className="input" type={show ? "text" : "password"} autoComplete="current-password" required maxLength={200} value={password}
                    onChange={(e) => setPassword(e.target.value)} onKeyUp={capsCheck} onKeyDown={capsCheck} />
                  <button type="button" className="pw-toggle" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"} aria-pressed={show}>{show ? "Hide" : "Show"}</button>
                </div>
                {caps && <div className="small" style={{ color: "var(--warn)" }}>Caps Lock is on.</div>}
              </div>
              <button className="btn pri wide" disabled={busy}>{busy ? <><span className="spinner" /> Signing in…</> : "Sign in"}</button>
              <p className="muted small">Local sign-in is for development only. Production uses Microsoft single sign-on.</p>
            </form>
          )}

          <div className="secure-note">
            <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2" fill="none" stroke="currentColor" strokeWidth="1.8" /><path d="M8 10V7a4 4 0 0 1 8 0v3" fill="none" stroke="currentColor" strokeWidth="1.8" /></svg>
            <span>Secure sign-in. Your session lives on our server, not in this browser, and ends after a period of inactivity.</span>
          </div>
        </div>
      </section>
    </div>
  );
}
