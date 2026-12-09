import { Database } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { Badge, Card, DataTable, ErrorState, PageHeader, SkeletonCard } from "../../components";
import { useApi } from "../../hooks/useApi";
import { SYSTEM_LABEL } from "../../lib/status";
import type { Envelope, Overview } from "../../lib/types";

interface DatasetRow { dataset_id: string; system_id: string; business_name: string; domain: string; criticality: string; load_type: string; owner_team: string; layers: Record<string, string>; columns: number }

export default function Datasets() {
  const ds = useApi<Envelope & { datasets: DatasetRow[] }>("/datasets");
  const ov = useApi<Overview>("/overview");
  const nav = useNavigate();
  const status = new Map((ov.data?.latest?.by_dataset ?? []).map((d) => [d.dataset_id, d]));
  return (
    <div>
      <PageHeader eyebrow="Investigate" title="Datasets" icon={<Database size={18} />} meta={ds}
        why="Every configured dataset with its four layer objects, load type and latest reconciliation status. Open one to drill from the table down to columns and records." />
      {ds.error && !ds.data ? <ErrorState error={ds.error} onRetry={ds.refetch} /> : !ds.data ? <SkeletonCard lines={8} /> : (
        <Card testId="datasets-card">
          <DataTable rows={ds.data.datasets} rowKey={(r) => r.dataset_id} onRowClick={(r) => nav(`/datasets/${encodeURIComponent(r.dataset_id)}`)} testId="datasets-table"
            columns={[
              { key: "dataset_id", header: "Dataset", mono: true },
              { key: "system_id", header: "Source", render: (r) => SYSTEM_LABEL[r.system_id] ?? r.system_id },
              { key: "business_name", header: "Business name" },
              { key: "domain", header: "Domain" },
              { key: "criticality", header: "Criticality", render: (r) => <Badge value={r.criticality} /> },
              { key: "load_type", header: "Load" },
              { key: "columns", header: "Mapped cols", align: "right", mono: true },
              { key: "status", header: "Latest status", sortValue: (r) => status.get(r.dataset_id)?.status ?? "", render: (r) => <Badge value={status.get(r.dataset_id)?.status ?? null} /> },
              { key: "layers", header: "Silver object", render: (r) => <span className="font-mono text-ui-2xs">{r.layers.SILVER}</span> },
            ]} />
        </Card>
      )}
    </div>
  );
}
