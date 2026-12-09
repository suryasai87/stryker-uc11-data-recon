import { Database, GitBranch, Network, Waypoints } from "lucide-react";
import { ReactNode, useMemo } from "react";
import { EmptyState, ErrorBoundary, ErrorState, PageHeader, Skeleton, SourcePill } from "../../components";
import { useAppState } from "../../context/AppState";
import { useApi } from "../../hooks/useApi";
import { num } from "../../lib/format";
import { ErExplorer, toErModel } from "../../modules/datamodel";

/** The ER explorer over GET /api/data-model (Lakebase tables, declared domains, keys, relationships, architecture). */
export default function DataModel() {
  const { theme } = useAppState();
  const res = useApi<unknown>("/data-model");
  const model = useMemo(() => (res.data ? toErModel(res.data) : null), [res.data]);
  const meta = { source: res.source, as_of: res.as_of, degraded_reason: res.degraded_reason };

  let body: ReactNode;
  if (res.error && !res.data) body = <ErrorState title="The data model could not load" error={res.error} onRetry={res.refetch} />;
  else if (!model) body = <div className="space-y-3" role="status" aria-label="Loading data…"><Skeleton className="h-10 w-full" /><Skeleton className="h-[60vh] w-full rounded-xl" /></div>;
  else if (model.tables.length === 0) body = <EmptyState title="The data model is empty" message="The backend answered without any tables." />;
  else {
    const stats: [string, number, ReactNode][] = [
      ["UC tables", model.tables.filter((t) => t.store === "uc").length, <Database size={14} key="i" />],
      ["Lakebase tables", model.tables.filter((t) => t.store === "lakebase").length, <Database size={14} key="i" />],
      ["Domains", model.domains.length, <Network size={14} key="i" />],
      ["Foreign keys", model.relationships.length, <GitBranch size={14} key="i" />],
      ["Rows", model.tables.reduce((n, t) => n + (t.rowCount ?? 0), 0), <Waypoints size={14} key="i" />],
    ];
    body = (
      <>
        <div className="mb-4 flex flex-wrap gap-2" data-testid="data-model-stats">
          {stats.map(([label, v, icon]) => (
            <span key={label} className="glass inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-ui-xs">
              <span className="text-primary">{icon}</span>
              <span className="num text-ui-md font-medium">{num(v)}</span>
              <span className="text-muted-foreground">{label}</span>
            </span>
          ))}
          {(model.derived.domains || model.derived.relationships || model.derived.architecture) && (
            <span className="self-center text-ui-2xs text-warning" data-testid="data-model-derived">
              Derived in the browser: {[model.derived.domains && "domains", model.derived.relationships && "relationships", model.derived.architecture && "architecture"].filter(Boolean).join(", ")}
            </span>
          )}
        </div>
        <ErrorBoundary label="The data-model explorer">
          <ErExplorer model={model} dark={theme === "dark"} filePrefix="stryker-uc11-data-recon-data-model" height="min(74vh, 780px)"
            sourceSlot={<SourcePill {...meta} />} />
        </ErrorBoundary>
        <p className="mt-3 text-ui-2xs text-muted-foreground">{model.footnote}</p>
      </>
    );
  }
  return (
    <div data-testid="data-model-page">
      <PageHeader title="Data Model" icon={<Waypoints size={18} />} meta={meta}
        eyebrow="Platform" why="Architecture → domains → entities → columns: the source systems outside the boundary (referenced, never modified), the Source → Landing → Bronze → Silver tables being reconciled, the framework's published metadata and results, and the app's Lakebase operational state." />
      {body}
    </div>
  );
}
