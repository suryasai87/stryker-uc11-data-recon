import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { X } from "lucide-react";
import { ReactNode, useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";

function useDialog(open: boolean, onClose: () => void, busy: boolean) {
  const panel = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!open) return undefined;
    const opener = document.activeElement as HTMLElement | null;
    const t = setTimeout(() => {
      const p = panel.current;
      if (!p || p.contains(document.activeElement)) return;
      const first = p.querySelector<HTMLElement>("[data-autofocus], textarea, input, select");
      (first ?? p).focus();
    }, 30);
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    document.addEventListener("keydown", onKey);
    return () => {
      clearTimeout(t);
      document.removeEventListener("keydown", onKey);
      if (opener && typeof opener.focus === "function") opener.focus();
    };
  }, [open, onClose, busy]);
  return panel;
}

/** Centered modal dialog: Esc / backdrop closes (unless busy), focus moves in and returns to the opener. */
export function Modal({ open, onClose, title, subtitle, children, footer, width = 520, busy = false, testId = "modal" }: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  width?: number;
  busy?: boolean;
  testId?: string;
}) {
  const titleId = useId();
  const panel = useDialog(open, onClose, busy);
  if (typeof document === "undefined") return null;
  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-[900] grid place-items-center bg-black/55 p-4 backdrop-blur-sm"
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
          onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
          <motion.div ref={panel} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} data-testid={testId}
            initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 8 }}
            transition={{ type: "spring", stiffness: 260, damping: 26 }}
            style={{ width: `min(100%, ${width}px)` }}
            className="max-h-[92vh] overflow-y-auto rounded-2xl border border-border bg-popover p-5 text-popover-foreground shadow-2xl outline-none">
            <div className="mb-3 flex items-start justify-between gap-3">
              <div className="min-w-0">
                <h2 id={titleId} className="text-ui-lg font-bold leading-tight">{title}</h2>
                {subtitle && <div className="mt-0.5 text-ui-xs text-muted-foreground">{subtitle}</div>}
              </div>
              <button type="button" onClick={onClose} disabled={busy} aria-label="Close" className="rounded p-1 text-muted-foreground hover:bg-accent hover:text-foreground"><X size={16} /></button>
            </div>
            {children}
            {footer && <div className="mt-4 flex flex-wrap justify-end gap-2">{footer}</div>}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body,
  );
}

/** Right-side drawer for record details. */
export function SideDrawer({ open, onClose, title, subtitle, children, width = 680, testId = "side-drawer" }: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
  width?: number;
  testId?: string;
}) {
  const titleId = useId();
  const still = useReducedMotion();
  const panel = useDialog(open, onClose, false);
  if (typeof document === "undefined") return null;
  return createPortal(
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-[800] flex justify-end">
          <motion.div className="absolute inset-0 bg-black/45" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            transition={{ duration: still ? 0 : 0.2 }} onClick={onClose} aria-hidden />
          <motion.div ref={panel} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} data-testid={testId}
            initial={{ x: still ? 0 : width }} animate={{ x: 0 }} exit={{ x: still ? 0 : width }}
            transition={still ? { duration: 0 } : { type: "spring", stiffness: 260, damping: 30 }}
            style={{ width: `min(100vw, ${width}px)` }}
            className="relative flex h-full flex-col border-l border-border bg-card shadow-2xl outline-none">
            <div className="flex items-start justify-between gap-3 border-b border-border px-5 py-4">
              <div className="min-w-0">
                <h2 id={titleId} className="break-words text-ui-lg font-bold">{title}</h2>
                {subtitle && <div className="mt-0.5 text-ui-xs text-muted-foreground">{subtitle}</div>}
              </div>
              <button type="button" onClick={onClose} aria-label="Close" className="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground"><X size={16} /></button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>,
    document.body,
  );
}
