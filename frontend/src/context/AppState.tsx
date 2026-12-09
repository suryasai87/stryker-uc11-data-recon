import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useApi } from "../hooks/useApi";
import { VIEW_AS_KEY } from "../lib/api";
import type { Me } from "../lib/types";

export type Theme = "dark" | "light";

export interface AppState {
  theme: Theme;
  toggleTheme: () => void;
  /** Signed-in user (effective permissions honour the admin "View as role" switch). */
  me: Me | null;
  meLoaded: boolean;
  isAdmin: boolean;
  can: (perm: string) => boolean;
  viewAs: string | null;
  setViewAs: (role: string | null) => void;
  refetchMe: () => void;
}

const Ctx = createContext<AppState | null>(null);

export const STORAGE = { theme: "uc11-theme", sidebar: "uc11-sidebar-collapsed" } as const;

const read = (k: string): string | null => {
  try { return localStorage.getItem(k); } catch { return null; }
};
const write = (k: string, v: string | null) => {
  try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch { /* private mode */ }
};

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(() => (read(STORAGE.theme) === "light" ? "light" : "dark"));
  const [viewAs, setViewAsState] = useState<string | null>(() => read(VIEW_AS_KEY));
  useEffect(() => {
    const el = document.documentElement;
    el.classList.toggle("dark", theme === "dark");
    el.classList.toggle("light", theme === "light");
    write(STORAGE.theme, theme);
  }, [theme]);
  const toggleTheme = useCallback(() => setTheme((t) => (t === "dark" ? "light" : "dark")), []);
  const me = useApi<Me>("/me");
  const { refetch } = me;
  const setViewAs = useCallback((role: string | null) => {
    write(VIEW_AS_KEY, role);
    setViewAsState(role);
    refetch();
  }, [refetch]);
  const value = useMemo<AppState>(() => ({
    theme, toggleTheme, me: me.data, meLoaded: !me.loading, isAdmin: me.data?.is_admin === true,
    can: (perm: string) => !!me.data?.permissions.includes(perm), viewAs, setViewAs, refetchMe: refetch,
  }), [theme, toggleTheme, me.data, me.loading, refetch, viewAs, setViewAs]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAppState(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAppState must be used inside <AppStateProvider>");
  return v;
}
