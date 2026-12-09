import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiGet, isEnvelope, toApiError } from "../lib/api";
import type { Source } from "../lib/types";

export interface ApiState<T> {
  data: T | null;
  /** Which tier served the read (null for non-envelope endpoints such as /api/me). */
  source: Source | null;
  as_of: string | null;
  degraded_reason: string | null;
  /** True during the first load and explicit refetches (polls are silent). */
  loading: boolean;
  error: ApiError | null;
  /** Re-fetch, keeping the previous data on screen while it loads. */
  refetch: () => void;
}

export interface UseApiOptions {
  /** Poll every N ms (silently: no loading flag; a failed poll keeps the last good data). Paused while the tab is hidden. */
  pollMs?: number;
}

interface Inner<T> { data: T | null; loading: boolean; error: ApiError | null }

/**
 * GET an /api path. `path = null` skips the request (e.g. until a required id is known). Re-fetches when `path`
 * changes; ignores stale responses (only the newest request may write state).
 */
export function useApi<T>(path: string | null, opts: UseApiOptions = {}): ApiState<T> {
  const { pollMs } = opts;
  const [state, setState] = useState<Inner<T>>({ data: null, loading: path !== null, error: null });
  const seq = useRef(0);
  const pathRef = useRef(path);
  pathRef.current = path;
  const [tick, setTick] = useState(0);
  const refetch = useCallback(() => setTick((t) => t + 1), []);

  const run = useCallback((mode: "load" | "poll") => {
    const p = pathRef.current;
    if (p === null) return;
    const my = ++seq.current;
    if (mode === "load") setState((s) => ({ ...s, loading: true, error: null }));
    apiGet<T>(p)
      .then((body) => {
        if (my !== seq.current) return;
        setState({ data: body, loading: false, error: null });
      })
      .catch((e: unknown) => {
        if (my !== seq.current) return;
        const err = toApiError(e);
        setState((s) => (mode === "poll" && s.data !== null ? { ...s, loading: false } : { ...s, loading: false, error: err }));
      });
  }, []);

  useEffect(() => {
    if (path === null) {
      seq.current += 1;
      setState((s) => ({ ...s, loading: false }));
      return;
    }
    run("load");
  }, [path, tick, run]);

  useEffect(() => {
    if (!pollMs || path === null) return undefined;
    const id = setInterval(() => {
      if (typeof document !== "undefined" && document.hidden) return;
      run("poll");
    }, pollMs);
    return () => clearInterval(id);
  }, [pollMs, path, run]);

  const env = isEnvelope(state.data) ? state.data : null;
  return {
    data: state.data,
    source: env?.source ?? null,
    as_of: env?.as_of ?? null,
    degraded_reason: env?.degraded_reason ?? null,
    loading: state.loading,
    error: state.error,
    refetch,
  };
}

/** The value after it has stopped changing for `ms` (search-as-you-type). */
export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}
