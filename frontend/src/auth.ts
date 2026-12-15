/** Sign-in: Microsoft Entra ID (MSAL, production) or local email/password (development).
 * The backend's /auth/config says which mode is active. */
import type { PublicClientApplication } from "@azure/msal-browser";

export interface AuthConfig {
  mode: "entra" | "local";
  tenant_id: string | null;
  api_client_id: string | null;
  spa_client_id: string | null;
  app_name: string;
  timezone: string;
  ai_enabled: boolean;
  email_enabled: boolean;
}

const KEY = "spt-token";
let config: AuthConfig | null = null;
let msal: PublicClientApplication | null = null;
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
  const res = await fetch(((import.meta.env.VITE_API_BASE as string | undefined) ?? "/api/v1") + "/auth/config");
  config = (await res.json()) as AuthConfig;
  if (config.mode === "entra" && config.spa_client_id && config.tenant_id) {
    const { PublicClientApplication } = await import("@azure/msal-browser");
    msal = new PublicClientApplication({
      auth: { clientId: config.spa_client_id, authority: `https://login.microsoftonline.com/${config.tenant_id}`, redirectUri: window.location.origin },
      cache: { cacheLocation: "sessionStorage" },
    });
    await msal.initialize();
    const r = await msal.handleRedirectPromise();
    if (r?.account) msal.setActiveAccount(r.account);
    else if (msal.getAllAccounts()[0]) msal.setActiveAccount(msal.getAllAccounts()[0]);
  }
  return config;
}

const scopes = () => [`api://${config?.api_client_id}/access_as_user`];

export async function getToken(): Promise<string | null> {
  if (config?.mode === "entra" && msal) {
    const account = msal.getActiveAccount();
    if (!account) return null;
    try {
      return (await msal.acquireTokenSilent({ scopes: scopes(), account })).accessToken;
    } catch {
      await msal.acquireTokenRedirect({ scopes: scopes(), account });
      return null;
    }
  }
  return sessionStorage.getItem(KEY);
}

export function isSignedIn(): boolean {
  if (config?.mode === "entra") return !!msal?.getActiveAccount();
  return !!sessionStorage.getItem(KEY);
}

export async function signInMicrosoft(): Promise<void> {
  await msal?.loginRedirect({ scopes: scopes() });
}

export async function signInLocal(email: string, password: string): Promise<void> {
  const res = await fetch(((import.meta.env.VITE_API_BASE as string | undefined) ?? "/api/v1") + "/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.message ?? data.detail ?? "Sign-in failed");
  sessionStorage.setItem(KEY, data.access_token);
  emit();
}

export function signOut(): void {
  sessionStorage.removeItem(KEY);
  if (config?.mode === "entra" && msal) {
    void msal.logoutRedirect();
    return;
  }
  emit();
}
