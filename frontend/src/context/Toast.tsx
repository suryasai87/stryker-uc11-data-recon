import { AnimatePresence, motion } from "framer-motion";
import { CheckCircle2, Info, TriangleAlert, X } from "lucide-react";
import { createContext, ReactNode, useCallback, useContext, useMemo, useRef, useState } from "react";
import { ApiError } from "../lib/api";

export type ToastKind = "success" | "error" | "info";
export interface ToastItem { id: number; kind: ToastKind; title: string; detail?: string }

export interface ToastApi {
  success: (title: string, detail?: string) => void;
  error: (title: string, detail?: string) => void;
  info: (title: string, detail?: string) => void;
  /** Error toast with the server's own words ({detail}); 409 / 403 get a plain-language title. */
  fromError: (e: unknown, title?: string) => void;
}

const Ctx = createContext<ToastApi | null>(null);

const ICON: Record<ToastKind, ReactNode> = {
  success: <CheckCircle2 size={16} className="text-success" />,
  error: <TriangleAlert size={16} className="text-destructive" />,
  info: <Info size={16} className="text-info" />,
};
const BORDER: Record<ToastKind, string> = { success: "border-success/45", error: "border-destructive/50", info: "border-info/45" };

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const next = useRef(1);
  const dismiss = useCallback((id: number) => setItems((xs) => xs.filter((t) => t.id !== id)), []);
  const push = useCallback((kind: ToastKind, title: string, detail?: string) => {
    const id = next.current++;
    setItems((xs) => [...xs.slice(-4), { id, kind, title, detail }]);
    setTimeout(() => dismiss(id), kind === "error" ? 9000 : 5000);
  }, [dismiss]);
  const api = useMemo<ToastApi>(() => ({
    success: (t, d) => push("success", t, d),
    error: (t, d) => push("error", t, d),
    info: (t, d) => push("info", t, d),
    fromError: (e, title) => {
      const err = e instanceof ApiError ? e : null;
      const detail = err ? err.detail : e instanceof Error ? e.message : String(e);
      const t = title ?? (err?.status === 409 ? "Changed by someone else" : err?.status === 403 ? "Not allowed" : err?.status === 503 ? "Not saved — the store is unavailable" : "That did not work");
      push("error", t, detail);
    },
  }), [push]);
  return (
    <Ctx.Provider value={api}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[1500] flex w-[min(92vw,380px)] flex-col gap-2" data-testid="toasts">
        <AnimatePresence initial={false}>
          {items.map((t) => (
            <motion.div key={t.id} layout initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, x: 40 }}
              transition={{ duration: 0.3, ease: "easeOut" }}
              role={t.kind === "error" ? "alert" : "status"} data-testid={`toast-${t.kind}`}
              className={`pointer-events-auto flex items-start gap-2.5 rounded-xl border bg-popover p-3 text-popover-foreground shadow-2xl ${BORDER[t.kind]}`}>
              <span className="mt-0.5 shrink-0">{ICON[t.kind]}</span>
              <div className="min-w-0 flex-1">
                <div className="text-ui-sm font-semibold">{t.title}</div>
                {t.detail && <div className="mt-0.5 break-words text-ui-xs text-muted-foreground">{t.detail}</div>}
              </div>
              <button type="button" onClick={() => dismiss(t.id)} aria-label="Dismiss notification" className="rounded p-0.5 text-muted-foreground hover:text-foreground"><X size={14} /></button>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </Ctx.Provider>
  );
}

export function useToast(): ToastApi {
  const v = useContext(Ctx);
  if (!v) throw new Error("useToast must be used inside <ToastProvider>");
  return v;
}
