// Thin fetch layer for /api. Reads answer 200 with a flat Envelope ({source, as_of, degraded_reason, ...payload});
// writes answer 2xx or {detail, code} — every failure is thrown as ApiError so pages can tell 400 / 403 / 404 /
// 409 / 503 apart and show the server's own words.
import type { Envelope, Source } from "./types";

export class ApiError extends Error {
  status: number;
  code: string;
  detail: string;
  constructor(status: number, detail: string, code = "error") {
    super(detail || `Request failed (${status})`);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail || `Request failed (${status})`;
  }
}

/** Accepts "/overview", "overview" or "/api/overview" and returns "/api/overview". */
export function apiUrl(path: string): string {
  if (/^https?:\/\//.test(path)) return path;
  const p = path.startsWith("/") ? path : `/${path}`;
  return p.startsWith("/api/") || p === "/api" ? p : `/api${p}`;
}

/** Build "path?a=1&b=x", skipping null / undefined / "" values. */
export function withQuery(path: string, params: Record<string, string | number | boolean | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === null || v === undefined || v === "") continue;
    q.set(k, String(v));
  }
  const s = q.toString();
  if (!s) return path;
  return `${path}${path.includes("?") ? "&" : "?"}${s}`;
}

async function parse(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

function toError(status: number, body: unknown): ApiError {
  if (body && typeof body === "object") {
    const b = body as Record<string, unknown>;
    let detail = `Request failed (${status})`;
    if (typeof b.detail === "string") detail = b.detail;
    else if (Array.isArray(b.detail)) {
      // FastAPI validation errors: [{loc, msg}] → "field: msg; …"
      detail = b.detail.map((d) => {
        const o = (d ?? {}) as { loc?: unknown[]; msg?: string };
        const field = Array.isArray(o.loc) ? o.loc.filter((x) => x !== "body").join(".") : "";
        return field ? `${field}: ${o.msg ?? "invalid"}` : o.msg ?? "invalid";
      }).join("; ");
    }
    return new ApiError(status, detail, typeof b.code === "string" ? b.code : `http_${status}`);
  }
  return new ApiError(status, typeof body === "string" && body.length > 0 && body.length < 300 ? body : `Request failed (${status})`, `http_${status}`);
}

export function toApiError(e: unknown): ApiError {
  if (e instanceof ApiError) return e;
  return new ApiError(0, e instanceof Error ? e.message : String(e), "client");
}

export const VIEW_AS_KEY = "uc11-view-as";

/** Admin-only persona switch: sent on every request; the server ignores it for non-admins. */
function viewAsHeader(): Record<string, string> {
  try {
    const v = localStorage.getItem(VIEW_AS_KEY);
    return v ? { "X-View-As-Role": v } : {};
  } catch {
    return {};
  }
}

export async function apiGet<T = unknown>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(apiUrl(path), { ...init, headers: { Accept: "application/json", ...viewAsHeader(), ...(init?.headers || {}) } });
  } catch {
    throw new ApiError(0, "The app backend is unreachable — check your connection and retry.", "network");
  }
  const body = await parse(res);
  if (!res.ok) throw toError(res.status, body);
  return body as T;
}

export async function apiSend<T = unknown>(method: "POST" | "PUT" | "DELETE", path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(apiUrl(path), {
      method,
      headers: { Accept: "application/json", ...viewAsHeader(), ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "The app backend is unreachable — nothing was saved.", "network");
  }
  const parsed = await parse(res);
  if (!res.ok) throw toError(res.status, parsed);
  return parsed as T;
}

/** Writes. Each throws ApiError({status, detail, code}) on a non-2xx answer. */
export const api = {
  get: apiGet,
  post: <T = unknown>(path: string, body: unknown = {}) => apiSend<T>("POST", path, body),
  put: <T = unknown>(path: string, body: unknown) => apiSend<T>("PUT", path, body),
  del: <T = unknown>(path: string) => apiSend<T>("DELETE", path),
};

const SOURCES: Source[] = ["lakebase", "warehouse", "synthetic"];

/** True when a response body carries the read Envelope fields. */
export function isEnvelope(body: unknown): body is Envelope {
  return !!body && typeof body === "object" && SOURCES.includes((body as { source?: Source }).source as Source);
}

/** A 409 means someone else changed the record first (stale version / already open). */
export const isConflict = (e: unknown) => e instanceof ApiError && e.status === 409;
export const isForbidden = (e: unknown) => e instanceof ApiError && e.status === 403;
