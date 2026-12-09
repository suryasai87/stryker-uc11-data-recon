# Data-model explorer (Architecture → Domains → Entities → Columns)

A zoomable ER explorer for a Databricks app's data page: systems of record outside the Databricks boundary,
Unity Catalog medallion layers + Lakebase as swimlanes, business domains, entities and columns with logical FKs.
Mouse-wheel / pinch zoom, pan, Fit to screen, click to zoom in, breadcrumb / Zoom out, hover traces relationships,
table drawer, **Export SVG** (vector, logos embedded) and **Download PNG** (2×) of the current level.

Ported from the IQVIA Knowledge app ERD (`iqvia-knowledge-orchestration/frontend/src/pages/data-model/`): the
curve / crow's-foot / anchor geometry, the SVG exporter and the xyflow overlay technique come from there.

## Files

| File | Role | App-specific? |
|---|---|---|
| `types.ts` | The generic `ErModel` (tables, domains, relationships, lanes, architecture) | no |
| `adapter.ts` | `toErModel(payload)` — MAPA `/api/data-model` → `ErModel`; derives what a payload lacks | **yes** |
| `config.ts` | Databricks products + default medallion lanes (bronze · silver · gold · ML · Lakebase) | defaults |
| `layout.ts` | Deterministic layouts for the 4 levels (one shared lanes × domain-columns grid) | no |
| `ErExplorer.tsx` | Toolbar, breadcrumb, animated level changes, drawers, export | no |
| `ErCanvas.tsx` | `@xyflow/react` canvas (lazy chunk) | no |
| `exportSvg.ts` | `renderErSvg`, `svgToPngBlob`, `exportLevel` (loaded on first export) | no |
| `Drawers.tsx`, `Legend.tsx`, `paint.tsx`, `relations.ts`, `ui.tsx`, `logos/` | details, colours, primitives, logos | no |

The module depends only on `react`, `framer-motion`, `lucide-react` and `@xyflow/react@12.12.1`, plus the usual
design-token utility classes (`bg-card`, `border-border`, `text-muted-foreground`, `bg-primary`, `bg-muted`, …).

## Drop it into another app

1. `npm install --save-exact @xyflow/react@12.12.1 --registry https://npm-proxy.dev.databricks.com/`
2. Copy this folder to `frontend/src/modules/datamodel/` (no `index.tsx`, so a module-page glob won't pick it up).
3. Replace `adapter.ts` with one for your payload (or shape your endpoint like MAPA's — see below). Keep
   `TABLE_LABELS` for nicer entity names; set lanes in `config.ts` if your layers differ.
4. Mount it:
   ```tsx
   import { ErExplorer, toErModel } from "@/modules/datamodel";
   const model = useMemo(() => toErModel(data), [data]);
   <ErExplorer model={model} sourceSlot={<SourcePill />} filePrefix="myapp-data-model" dark={theme === "dark"} />
   ```
5. vitest: jsdom lacks `DOMMatrixReadOnly` (xyflow reads the zoom from it) — add the shim from
   `frontend/src/test/setup.ts`.

## Payload the MAPA adapter reads (`GET /api/data-model`, additive fields in bold)

`{catalog, schemas[{name, layer, full_name, comment, tables[{table, name, full_name, layer, comment, row_count, columns[{name, type, comment}], `**`primary_key, primary_key_source, domain`**`}]}], lakebase{schema, tier, tables[{name, primary_key, columns[{name, type, nullable, comment}], `**`domain`**`}]}, `**`domains`**`[{id, name, summary, tables[ids]}], `**`relationships`**`[{id, from, to, label, from_table, from_columns, to_table, to_columns, kind}], `**`architecture`**`{nodes[{id, label, vendor, kind, zone, col, row, lane, products, logo, mono, summary, facts, items, tables, rows, targets}], edges[{from, to, label, kind}]}}`

Table ids are `<logical schema>.<table>` for Unity Catalog and `<pg schema>.<table>` for Lakebase. Relationship ends
are `"schema.table.col"` or `"schema.table.(a,b)"`, from = referencing (many) end. Architecture nodes sit on a grid:
`zone: "outside"` nodes stack in the left panel; inside nodes use `col ≥ 1`, `row ≥ 0`; `lane` makes a node drill
into that lane's domains; `targets` are the tables an outside system lands in (dashed links on the ER levels).

Missing `domains` → one domain per layer; missing `relationships` → derived from `*_id` columns that match another
table's single-column key; missing `architecture` → one node per layer; missing keys → leading `*_id` column. The
UI says what was derived. The backend side lives in `app/domain/er_model.py` (tests: `tests/test_er_model.py`).
