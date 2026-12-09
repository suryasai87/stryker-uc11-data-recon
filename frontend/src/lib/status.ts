import type { Pair, Status } from "./types";

export type Tone = "success" | "warning" | "danger" | "info" | "neutral" | "twin" | "primary" | "lava";

export const STATUS_TONE: Record<string, Tone> = {
  PASS: "success", WARNING: "warning", FAIL: "danger", ERROR: "twin", SKIPPED: "neutral",
  SUCCEEDED: "success", PARTIAL: "warning", FAILED: "danger", RUNNING: "info", NOT_RUN: "neutral",
  OPEN: "danger", ACKNOWLEDGED: "warning", IN_PROGRESS: "info", RESOLVED: "success", ACCEPTED_EXPECTED: "primary",
  DRAFT: "neutral", SUBMITTED: "info", APPROVED: "success", REJECTED: "danger", PUBLISHED: "primary", WITHDRAWN: "neutral",
  ONBOARDED: "primary", ADOPTED: "primary", PENDING: "info", SENT: "success", SIMULATED: "warning",
  CRITICAL: "lava", HIGH: "danger", MEDIUM: "warning", LOW: "info",
  MATCH: "success", EXPECTED_DIFFERENCE: "primary", DISCREPANCY: "danger", NOT_EVALUATED: "neutral",
  DETECTED: "success", MISMATCH: "danger", NOT_EXERCISED: "neutral", EXPECTED: "primary", INFO: "neutral",
};
export const toneOf = (s: string | null | undefined): Tone => (s ? STATUS_TONE[s] ?? "neutral" : "neutral");

export const STATUS_HSL: Record<Status, string> = {
  PASS: "hsl(var(--success))", WARNING: "hsl(var(--warning))", FAIL: "hsl(var(--destructive))", ERROR: "hsl(var(--twin))", SKIPPED: "hsl(var(--muted-foreground))",
};

export const PAIRS: { code: Pair; label: string; short: string; left: string; right: string | null }[] = [
  { code: "SRC_LND", label: "Source ↔ Landing", short: "Src↔Lnd", left: "Source", right: "Landing" },
  { code: "LND_BRZ", label: "Landing ↔ Bronze", short: "Lnd↔Brz", left: "Landing", right: "Bronze" },
  { code: "BRZ_SLV", label: "Bronze ↔ Silver", short: "Brz↔Slv", left: "Bronze", right: "Silver" },
  { code: "SRC_SLV", label: "Source ↔ Silver (end-to-end)", short: "Src↔Slv", left: "Source", right: "Silver" },
  { code: "SLV_DQ", label: "Silver data quality", short: "Silver DQ", left: "Silver", right: null },
];
export const pairLabel = (p: string) => PAIRS.find((x) => x.code === p)?.label ?? p;
export const pairShort = (p: string) => PAIRS.find((x) => x.code === p)?.short ?? p;

export const CHECK_LABEL: Record<string, string> = {
  ROW_COUNT: "Record count", SCHEMA: "Schema & column names", DATA_TYPE: "Data types", KEY_RECON: "Missing / additional records",
  NULL_PROFILE: "Nulls introduced", COLUMN_VALUE: "Column values", HASH_RECON: "Hash reconciliation", NULL_CHECK: "Mandatory columns",
  DUPLICATE_EXACT: "Exact duplicates", DUPLICATE_KEY: "Key duplicates",
};
export const checkLabel = (c: string) => CHECK_LABEL[c] ?? c;

export const SYSTEM_LABEL: Record<string, string> = {
  SAP: "SAP ECC", SFDC: "Salesforce", ORACLE: "Oracle EBS", JDE: "JD Edwards", ADLS: "ADLS files",
};
const RANK: Record<string, number> = { SKIPPED: 0, PASS: 1, WARNING: 2, FAIL: 3, ERROR: 4 };
export const worst = (xs: (string | null | undefined)[]): Status =>
  (xs.reduce<string>((a, b) => ((RANK[b ?? ""] ?? 0) > (RANK[a] ?? 0) ? (b as string) : a), "SKIPPED") as Status);
