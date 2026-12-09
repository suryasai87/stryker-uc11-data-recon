import { InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes, useId } from "react";

export const INPUT = "w-full rounded-lg border border-input bg-background/60 px-3 py-2 text-ui-sm outline-none transition focus:border-ring disabled:opacity-60 aria-[invalid=true]:border-destructive";
export const SELECT = `${INPUT} pr-8`;

/** Label + control + hint / error. The control gets the id, aria-describedby and aria-invalid. */
export function Field({ label, hint, error, children, className = "" }: {
  label: ReactNode;
  hint?: ReactNode;
  error?: string | null;
  className?: string;
  children: (ids: { id: string; describedBy: string | undefined; invalid: boolean }) => ReactNode;
}) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errId = `${id}-err`;
  const describedBy = [hint ? hintId : null, error ? errId : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className={`min-w-0 ${className}`}>
      <label htmlFor={id} className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">{label}</label>
      {children({ id, describedBy, invalid: !!error })}
      {hint && !error && <p id={hintId} className="mt-1 text-ui-2xs leading-relaxed text-muted-foreground">{hint}</p>}
      {error && <p id={errId} role="alert" className="mt-1 text-ui-2xs font-semibold text-destructive">{error}</p>}
    </div>
  );
}

export function TextInput({ label, hint, error, className, ...rest }: InputHTMLAttributes<HTMLInputElement> & { label: ReactNode; hint?: ReactNode; error?: string | null }) {
  return (
    <Field label={label} hint={hint} error={error} className={className}>
      {({ id, describedBy, invalid }) => <input id={id} aria-describedby={describedBy} aria-invalid={invalid} className={INPUT} {...rest} />}
    </Field>
  );
}

export function TextArea({ label, hint, error, className, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement> & { label: ReactNode; hint?: ReactNode; error?: string | null }) {
  return (
    <Field label={label} hint={hint} error={error} className={className}>
      {({ id, describedBy, invalid }) => <textarea id={id} aria-describedby={describedBy} aria-invalid={invalid} rows={3} className={`${INPUT} resize-y`} {...rest} />}
    </Field>
  );
}

export function SelectInput({ label, hint, error, className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement> & { label: ReactNode; hint?: ReactNode; error?: string | null }) {
  return (
    <Field label={label} hint={hint} error={error} className={className}>
      {({ id, describedBy, invalid }) => <select id={id} aria-describedby={describedBy} aria-invalid={invalid} className={SELECT} {...rest}>{children}</select>}
    </Field>
  );
}
