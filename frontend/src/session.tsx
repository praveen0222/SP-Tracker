import { createContext, useContext, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { get } from "./api";
import type { AuthConfig } from "./auth";

export interface Me {
  id: number;
  email: string;
  name: string;
  role: string;
  permissions: string[];
  preferences: Record<string, string>;
  csrf_token?: string;
  session?: { idle_minutes: number; expires_at: string };
}
export interface Lists {
  shifts: { id: number; label: string; start_time: string; end_time: string; active: boolean; notes?: string }[];
  directors: { id: number; name: string; email?: string; region?: string; active: boolean; phone?: string }[];
  credential_types: { id: number; name: string; expires: boolean; validity_months?: number; required_by_default: boolean; active: boolean }[];
  recruiters: { id: number; name: string }[];
  tags: { id: number; name: string; color: string }[];
}

interface Session {
  me: Me;
  config: AuthConfig;
  can: (perm: string) => boolean;
}
const Ctx = createContext<Session | null>(null);

export function SessionProvider({ me, config, children }: { me: Me; config: AuthConfig; children: ReactNode }) {
  return <Ctx.Provider value={{ me, config, can: (p) => me.permissions.includes(p) }}>{children}</Ctx.Provider>;
}
export function useSession(): Session {
  const s = useContext(Ctx);
  if (!s) throw new Error("No session");
  return s;
}
export function useLists() {
  return useQuery({ queryKey: ["lists"], queryFn: () => get<Lists>("/lists"), staleTime: 5 * 60_000 });
}
