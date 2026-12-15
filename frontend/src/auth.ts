/** Sign-in. The browser never holds a token: the API keeps the session and gives the browser only an
 * HttpOnly cookie that JavaScript cannot read. Changes are protected with a CSRF token kept in memory
 * (never in localStorage/sessionStorage). Microsoft sign-in runs on the server (/auth/microsoft/start). */

export interface AuthConfig {
  mode: "entra" | "local";
  app_name: string;
  timezone: string;
  ai_enabled: boolean;
  email_enabled: boolean;
}

export const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api/v1";

let config: AuthConfig | null = null;
let csrf: string | null = null;
let endedReason: string | null = null;
const listeners = new Set<() => void>();

export const onAuthChange = (fn: () => void) => {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
};
const emit = () => listeners.forEach((f) => f());

export async function loadAuthConfig(): Promise<AuthConfig> {
  if (config) return config;
  const res = await fetch(API_BASE + "/auth/config", { credentials: "same-origin" });
  if (!res.ok) throw new Error("config");
  config = (await res.json()) as AuthConfig;
  return config;
}

export const getCsrf = () => csrf;
export const setCsrf = (t: string | null) => {
  csrf = t;
};

/** Why the last session ended (shown once on the sign-in page). */
export function takeEndedReason(): string | null {
  const r = endedReason;
  endedReason = null;
  return r;
}

/** Called by the API helper when the server says the session is gone (idle, expired, revoked). */
export function sessionEnded(reason = "Your session has ended. Please sign in again."): void {
  if (!csrf) return;
  csrf = null;
  endedReason = reason;
  emit();
}

export function signInMicrosoft(next = window.location.pathname): void {
  window.location.assign(`${API_BASE}/auth/microsoft/start?next=${encodeURIComponent(next)}`);
}

export async function signInLocal(email: string, password: string): Promise<void> {
  const res = await fetch(API_BASE + "/auth/login", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.message ?? data.detail ?? "Sign-in failed");
  csrf = data.csrf_token;
  emit();
}

export async function signOut(): Promise<void> {
  let logoutUrl: string | null = null;
  try {
    const res = await fetch(API_BASE + "/auth/logout", { method: "POST", credentials: "same-origin", headers: csrf ? { "X-CSRF-Token": csrf } : {} });
    logoutUrl = (await res.json().catch(() => ({}))).logout_url ?? null;
  } finally {
    csrf = null;
    if (logoutUrl) window.location.assign(logoutUrl);
    else emit();
  }
}

/** Messages for ?login_error=… set by the server after a failed Microsoft sign-in. */
export const LOGIN_ERRORS: Record<string, string> = {
  no_access: "Your Microsoft account isn't set up for SP Tracker yet. Ask an administrator to invite you.",
  cancelled: "Sign-in was cancelled.",
  verify: "We couldn't verify the sign-in. Please try again.",
  microsoft: "Microsoft sign-in didn't complete. Please try again.",
};
