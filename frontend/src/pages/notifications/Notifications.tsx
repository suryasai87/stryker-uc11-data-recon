import { Bell, RefreshCw, Route } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, DataTable, EmptyState, ErrorState, Modal, PageHeader, SkeletonCard } from "../../components";
import { useAppState } from "../../context/AppState";
import { useToast } from "../../context/Toast";
import { useApi } from "../../hooks/useApi";
import { api } from "../../lib/api";
import { ago, dateTime } from "../../lib/format";
import type { Envelope, Notification } from "../../lib/types";

interface Payload extends Envelope { messages: Notification[]; routes: { route_id: number; severity: string; channel: string; recipient: string; active: boolean }[]; channels: Record<string, string> }

export default function Notifications() {
  const res = useApi<Payload>("/notifications", { pollMs: 30000 });
  const { can } = useAppState();
  const toast = useToast();
  const [open, setOpen] = useState<Notification | null>(null);
  const d = res.data;
  async function dispatch() {
    try { const r = await api.post<{ dispatch: Record<string, number>; sla: Record<string, number> }>("/notifications/dispatch"); toast.success("Outbox dispatched", `${JSON.stringify(r.dispatch)} · SLA ${JSON.stringify(r.sla)}`); res.refetch(); }
    catch (e) { toast.fromError(e); }
  }
  return (
    <div>
      <PageHeader eyebrow="Platform" title="Notifications" icon={<Bell size={18} />} meta={res}
        why="Alerts for new failures of critical/high checks, SLA reminders and escalations computed from triage-item age, and run summaries — routed by severity to Teams, email and in-app. Channels without a configured webhook / SMTP relay are SIMULATED and fully rendered here."
        actions={<Button icon={<RefreshCw size={14} />} disabled={!can("notifications.retry")} onClick={dispatch} data-testid="dispatch-button">Dispatch now</Button>} />
      {res.error && !d ? <ErrorState error={res.error} onRetry={res.refetch} /> : !d ? <SkeletonCard lines={8} /> : (
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-3" data-testid="channels">
            {Object.entries(d.channels).map(([k, v]) => (
              <div key={k} className="glass rounded-xl p-3"><div className="text-ui-xs font-bold uppercase text-muted-foreground">{k.replace("_", "-")}</div><div className="text-ui-md font-semibold">{v}</div></div>
            ))}
          </div>
          <Card title="Outbox" subtitle="Newest first. Click a message to read it." testId="outbox">
            <DataTable rows={d.messages} rowKey={(m) => String(m.id)} onRowClick={setOpen} maxHeight={520} testId="outbox-table"
              columns={[
                { key: "created_at", header: "Created", render: (m) => <span className="text-ui-xs" title={dateTime(m.created_at)}>{ago(m.created_at)}</span> },
                { key: "kind", header: "Kind", render: (m) => <span className="text-ui-2xs font-bold">{m.kind}</span> },
                { key: "severity", header: "Severity", render: (m) => <Badge value={m.severity} /> },
                { key: "channel", header: "Channel" }, { key: "recipient", header: "Recipient", render: (m) => <span className="text-ui-xs">{m.recipient}</span> },
                { key: "subject", header: "Subject", render: (m) => <span className="line-clamp-2 text-ui-xs">{m.subject}</span> },
                { key: "status", header: "Status", render: (m) => <Badge value={m.status} title={m.last_error ?? undefined} /> },
              ]} empty={<EmptyState compact title="No notifications yet" />} />
          </Card>
          <Card title="Routing" icon={<Route size={15} />} subtitle="Severity → channel → recipient (role:, team: or owner)." testId="routes">
            <DataTable dense rows={d.routes} rowKey={(r) => String(r.route_id)} columns={[{ key: "severity", header: "Severity / kind", render: (r) => <Badge value={r.severity} /> }, { key: "channel", header: "Channel" }, { key: "recipient", header: "Recipient", mono: true }, { key: "active", header: "Active", render: (r) => (r.active ? "yes" : "no") }]} />
          </Card>
        </div>
      )}
      <Modal open={!!open} onClose={() => setOpen(null)} title={open?.subject ?? ""} subtitle={open ? `${open.channel} → ${open.recipient} · ${open.status}${open.last_error ? ` · ${open.last_error}` : ""}` : ""} width={680} testId="message-modal">
        <p className="whitespace-pre-wrap text-ui-sm leading-relaxed">{open?.body}</p>
      </Modal>
    </div>
  );
}
