import { Loader2 } from "lucide-react";
import { FormEvent, ReactNode, useEffect, useState } from "react";
import { Modal } from "./Overlay";
import { Button } from "./ui";
import { TextArea } from "./Field";

/** Minimum length of a required reason / note (the audit trail records it). */
export const MIN_REASON = 3;

/**
 * Collects a reason (or note) before a write. `required` blocks submit until it has MIN_REASON characters.
 * The parent performs the write in `onSubmit` and closes the dialog on success; errors are shown inline.
 */
export function ReasonDialog({ open, title, subtitle, summary, label = "Reason (required)", placeholder, confirmLabel = "Confirm", required = true,
  danger = false, onCancel, onSubmit, children, testId = "reason-dialog" }: {
  open: boolean;
  title: ReactNode;
  subtitle?: ReactNode;
  summary?: ReactNode;
  label?: string;
  placeholder?: string;
  confirmLabel?: string;
  required?: boolean;
  danger?: boolean;
  onCancel: () => void;
  onSubmit: (reason: string) => Promise<void>;
  children?: ReactNode;
  testId?: string;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (open) { setReason(""); setError(null); setBusy(false); }
  }, [open]);
  const ok = !required || reason.trim().length >= MIN_REASON;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ok || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onSubmit(reason.trim());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open={open} onClose={onCancel} title={title} subtitle={subtitle} busy={busy} testId={testId}>
      <form onSubmit={submit} className="space-y-3">
        {summary && <div className="rounded-lg border border-border bg-background/40 p-3 text-ui-sm">{summary}</div>}
        {children}
        <TextArea label={label} value={reason} onChange={(e) => setReason(e.target.value)} required={required}
          placeholder={placeholder ?? (required ? `Why — at least ${MIN_REASON} characters, recorded in the audit trail` : "Optional")}
          data-testid={`${testId}-reason`} data-autofocus="" />
        {error && <div role="alert" data-testid={`${testId}-error`} className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-ui-sm text-destructive">{error}</div>}
        <div className="flex justify-end gap-2">
          <Button onClick={onCancel} disabled={busy}>Cancel</Button>
          <Button type="submit" variant={danger ? "danger" : "primary"} disabled={!ok || busy} data-testid={`${testId}-confirm`}
            icon={busy ? <Loader2 size={14} className="animate-spin" /> : undefined}>{confirmLabel}</Button>
        </div>
      </form>
    </Modal>
  );
}
