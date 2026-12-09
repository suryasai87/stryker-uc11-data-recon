import { ExternalLink, MapPin } from "lucide-react";
import { Card } from "../../components/Card";
import { useApi } from "../../hooks/useApi";
interface PlatformResources { groups: { title: string; items: { label: string; value: string; url: string | null }[] }[] }

/** Deep links to every workspace resource this deployment runs on (GET /api/platform/resources). Renders nothing if empty or failed. */
export function WhereItRuns() {
  const { data, error } = useApi<PlatformResources>("/platform/resources");
  const groups = (Array.isArray(data?.groups) ? data!.groups : [])
    .filter((g) => g && Array.isArray(g.items) && g.items.length > 0);
  if (error || groups.length === 0) return null;
  return (
    <Card title="Where it runs" icon={<MapPin size={15} />} testId="where-it-runs"
      subtitle="Every workspace resource this deployment uses. Links open in a new tab — opening one uses your own permissions.">
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {groups.map((g) => (
          <div key={g.title} className="min-w-0 rounded-lg border border-border/80 bg-background/30 p-3" data-testid="resource-group">
            <div className="mb-1.5 text-ui-sm font-bold">{g.title}</div>
            {g.items.map((it, i) => (
              <div key={`${it.label}-${i}`} className="min-w-0 py-1">
                <div className="text-ui-2xs text-muted-foreground">{it.label}</div>
                {it.url ? (
                  <a href={it.url} target="_blank" rel="noreferrer" data-testid="resource-link"
                    className="inline-flex items-start gap-1 break-words font-mono text-ui-xs text-primary hover:underline [overflow-wrap:anywhere]">
                    <span>{it.value || it.label}</span><ExternalLink size={11} className="mt-0.5 shrink-0" aria-label="opens in a new tab" />
                  </a>
                ) : <span className="break-words font-mono text-ui-xs [overflow-wrap:anywhere]">{it.value || "—"}</span>}
              </div>
            ))}
          </div>
        ))}
      </div>
    </Card>
  );
}
