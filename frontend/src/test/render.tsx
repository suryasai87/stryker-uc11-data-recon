import { render, RenderOptions } from "@testing-library/react";
import { ReactElement, ReactNode } from "react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { vi } from "vitest";
import { AppStateProvider } from "../context/AppState";
import { ToastProvider } from "../context/Toast";

export type Fixture = unknown | { __status: number; __body?: unknown } | { __reject: true } | ((body: unknown, url: string) => unknown);

export interface Call { method: string; url: string; body: unknown }

/**
 * Stub fetch by URL prefix. Keys are "/api/x" (any method) or "POST /api/x" (that method only, preferred). The longest
 * matching prefix wins. A value of {__status, __body} answers that status; {__reject: true} simulates a network failure;
 * a function computes the body from the request. Unmatched URLs answer 404 {detail, code: "not_found"}.
 */
export function stubFetch(routes: Record<string, Fixture>) {
  const calls: Call[] = [];
  const keys = Object.keys(routes);
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method || "GET").toUpperCase();
    let body: unknown = undefined;
    if (typeof init?.body === "string") {
      try { body = JSON.parse(init.body); } catch { body = init.body; }
    }
    calls.push({ method, url, body });
    const match = (k: string) => {
      const m = /^(GET|POST|PUT|DELETE) (.+)$/.exec(k);
      return m ? m[1] === method && url.startsWith(m[2]) : url.startsWith(k);
    };
    const score = (k: string) => (/^(GET|POST|PUT|DELETE) /.test(k) ? 10000 : 0) + k.length;
    const key = keys.filter(match).sort((a, b) => score(b) - score(a))[0];
    let hit = key !== undefined ? routes[key] : undefined;
    if (typeof hit === "function") hit = (hit as (b: unknown, u: string) => unknown)(body, url);
    if (hit && typeof hit === "object" && "__reject" in (hit as object)) throw new TypeError("Failed to fetch");
    const h = hit as Record<string, unknown> | undefined;
    const status = h && typeof h === "object" && "__status" in h ? (h.__status as number) : key === undefined ? 404 : 200;
    const out = h && typeof h === "object" && "__status" in h ? h.__body ?? { detail: "error", code: "error" } : key === undefined ? { detail: `no fixture for ${method} ${url}`, code: "not_found" } : hit;
    return new Response(JSON.stringify(out), { status, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return { fn, calls, writes: () => calls.filter((c) => c.method !== "GET") };
}

/** Shows the current location so tests can assert navigation. */
export function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="location">{loc.pathname}{loc.search}</div>;
}

/** Render inside MemoryRouter + ToastProvider + AppStateProvider (providers via `wrapper`, so rerender keeps state). */
export function renderWithApp(ui: ReactElement, { route = "/", path, ...opts }: { route?: string; path?: string } & Omit<RenderOptions, "wrapper"> = {}) {
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[route]}>
      <ToastProvider>
        <AppStateProvider>
          {path
            ? <Routes><Route path={path} element={<>{children}<LocationProbe /></>} /><Route path="*" element={<LocationProbe />} /></Routes>
            : <>{children}<LocationProbe /></>}
        </AppStateProvider>
      </ToastProvider>
    </MemoryRouter>
  );
  return render(ui, { wrapper: Wrapper, ...opts });
}
