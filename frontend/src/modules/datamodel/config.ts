// Presentation defaults shared by every adapter: Databricks products (badges + legend) and the medallion swimlanes.
// An adapter may pass its own lanes; these cover the usual lakehouse layout (bronze → silver → gold → ML + Lakebase).
import type { ErLane, ErProduct } from "./types";

export const PRODUCTS: Record<string, ErProduct> = {
  "unity-catalog": { key: "unity-catalog", label: "Unity Catalog", role: "Governed tables, comments, permissions and lineage for every analytical layer" },
  "delta-lake": { key: "delta-lake", label: "Delta Lake", role: "Open table format of the medallion layers" },
  lakebase: { key: "lakebase", label: "Lakebase", role: "Managed Postgres for the app's transactional state and audit trail" },
  mlflow: { key: "mlflow", label: "MLflow", role: "Experiments, registered models in Unity Catalog and their explainability outputs" },
  genie: { key: "genie", label: "Genie", role: "Natural-language questions over governed views and KPI semantics" },
  "databricks-apps": { key: "databricks-apps", label: "Databricks Apps", role: "The app itself: reads governed views, writes only its own state" },
  databricks: { key: "databricks", label: "Databricks", role: "The platform boundary" },
  snowflake: { key: "snowflake", label: "Snowflake", role: "External governed data foundation (read in place)" },
};

/** Products the legend explains, in order. */
export const LEGEND_PRODUCTS = ["unity-catalog", "delta-lake", "lakebase", "mlflow", "genie", "databricks-apps"];

export const MEDALLION_LANES: ErLane[] = [
  { id: "source", title: "Source (simulated)", tag: "systems of record", hue: 214, sat: 30, products: ["unity-catalog", "delta-lake"],
    meaning: "SAP, Salesforce, Oracle EBS, JD Edwards as they exist in the source (simulated as UC schemas)", storage: "Unity Catalog Delta tables" },
  { id: "landing", title: "Landing / Raw", tag: "as extracted", hue: 22, sat: 78, products: ["unity-catalog", "delta-lake"],
    meaning: "Records as delivered (text), batch-tagged; batch control and rejects", storage: "Unity Catalog Delta tables" },
  { id: "bronze", title: "Bronze", tag: "typed history", hue: 36, sat: 70, products: ["unity-catalog", "delta-lake"],
    meaning: "Typed, append-only history of every batch", storage: "Unity Catalog Delta tables" },
  { id: "silver", title: "Silver", tag: "conformed", hue: 196, sat: 55, products: ["unity-catalog", "delta-lake"],
    meaning: "Conformed, deduplicated, CDC-applied business tables", storage: "Unity Catalog Delta tables" },
  { id: "recon", title: "Reconciliation", tag: "metadata · results", hue: 6, sat: 76, products: ["unity-catalog", "delta-lake"],
    meaning: "Published configuration, results, samples, audit, alerts and watermarks", storage: "Unity Catalog Delta tables + views" },
  // gold / ML lanes are unused by this app's payload; kept so the module's reference fixture lays out unchanged
  { id: "gold", title: "Gold", tag: "decision", hue: 40, sat: 88, products: ["unity-catalog", "delta-lake"],
    meaning: "Decision-ready facts and governed data products", storage: "Unity Catalog Delta tables + Genie views" },
  { id: "ml", title: "ML explainability", tag: "models", hue: 280, sat: 50, products: ["unity-catalog", "mlflow"],
    meaning: "Model cards, coefficients, SHAP and driver bridges", storage: "Unity Catalog tables; models in MLflow / UC" },
  { id: "lakebase", title: "Lakebase", tag: "operational", hue: 183, sat: 70, products: ["lakebase"],
    meaning: "Config authoring + approvals, triage, notifications, roles", storage: "Lakebase Postgres" },
];

/** A lane for a layer the defaults do not know (kept neutral so it never looks like a status colour). */
export function fallbackLane(id: string): ErLane {
  return { id, title: id.charAt(0).toUpperCase() + id.slice(1), tag: "layer", hue: 220, sat: 10, products: ["unity-catalog"],
    meaning: "", storage: "" };
}
