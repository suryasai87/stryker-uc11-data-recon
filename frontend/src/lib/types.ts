// API shapes (see app/backend/routers/api.py). Every read carries the Envelope fields.
export type Source = "lakebase" | "warehouse" | "synthetic";
export interface Envelope { source: Source; as_of: string | null; degraded_reason: string | null }
export type Status = "PASS" | "WARNING" | "FAIL" | "ERROR" | "SKIPPED";
export type Pair = "SRC_LND" | "LND_BRZ" | "BRZ_SLV" | "SRC_SLV" | "SLV_DQ";

export interface RoleInfo { role: string; label: string; help: string }
export interface Me {
  email: string; display_name: string | null; is_admin: boolean; admin_source: string | null; roles: string[];
  effective_role: string; effective_role_label: string; viewing_as: string | null; permissions: string[]; all_roles: RoleInfo[];
}
export interface Health {
  status: "ok" | "degraded"; version: string; tier: Source;
  lakebase: { configured: boolean; ok?: boolean; latency_ms?: number; error?: string };
  warehouse: { configured: boolean; open: boolean; last_error: string | null };
  migrations: { status: string; error: string | null };
  channels: Record<string, string>; kiosk: boolean; app_name: string;
  jobs: { recon: number | null; estate: number | null }; dashboard_id: string | null; dashboard_url: string | null; workspace_host: string | null;
}
export interface Finding {
  column_name: string | null; finding: string; level: string; object_name: string | null; left_value: string | null;
  right_value: string | null; affected: number | null; detail: string | null;
}
export interface Check {
  check_type: string; label?: string; rule_id: string; severity: string; status: Status; classification: string;
  observed: number; warn_threshold: number | null; fail_threshold: number | null; threshold_unit: string;
  metrics: Record<string, unknown>; root_cause: string; duration_ms: number; findings: Finding[];
}
export interface Unit {
  run_id: string; dataset_id: string; system_id: string; layer_pair: Pair; pair_label: string; left_layer: string;
  right_layer: string | null; left_object: string; right_object: string | null; window_kind: string; window_batches: string[];
  window_note: string; left_count: number | null; right_count: number | null; expected_right_count: number | null;
  unexplained_diff: number | null; left_total: number | null; right_total: number | null; status: Status;
  classification: string; n_checks: number; n_pass: number; n_warning: number; n_fail: number; n_error: number;
  root_cause: string | null; checks: Check[]; attempts: number; error: string | null; started_at: string; ended_at: string;
  task_key: string;
}
export interface RunRow {
  run_id: string; job_run_id: number | null; trigger_type: string; requested_by: string | null; mode: string;
  dataset_filter: string; config_version: number; started_at: string; ended_at: string | null; status: string;
  result: Status | null; datasets: number; units: number; checks: number; n_pass: number; n_warning: number; n_fail: number;
  n_error: number; n_skipped: number; n_expected: number; message: string | null;
}
export interface Sample {
  dataset_id: string; layer_pair: Pair; check_type: string; issue: string; record_key: string; column_name: string | null;
  left_value: string | null; right_value: string | null; batch_id: string | null;
}
export interface DatasetSummary {
  dataset_id: string; system_id: string; status: Status; n_pass: number; n_warning: number; n_fail: number; n_error: number;
  n_checks: number; pairs: Partial<Record<Pair, { status: Status; classification: string; left_count: number | null;
    right_count: number | null; unexplained_diff: number | null; window_kind: string }>>;
}
export interface Issue { dataset_id: string; system_id: string; layer_pair: Pair; check_type: string; status: Status; severity: string; observed: number; classification: string; root_cause: string }
export interface Summary {
  run: Partial<RunRow>; counts: Record<string, number>; by_dataset: DatasetSummary[];
  by_source: { system_id: string; status: Status; datasets: number; n_pass: number; n_warning: number; n_fail: number; n_error: number }[];
  layer_counts: { dataset_id: string; system_id: string; source: number | null; landing: number | null; bronze: number | null;
    silver: number | null; unexplained: Record<string, number | null>; window_kind: string | null }[];
  top_issues: Issue[];
  schema_diffs: (Finding & { dataset_id: string; layer_pair: Pair; check_type: string })[];
  duplicates: { dataset_id: string; check_type: string; key_type: string; key_columns: string[]; groups: number; surplus_rows: number; status: Status; samples: string[] }[];
  record_issues: { dataset_id: string; layer_pair: Pair; check_type: string; status: Status; missing: number; extra: number; rejected: number; mismatched: number; per_column: Record<string, number> }[];
}
export interface TrendRow { run_id: string; started_at: string; status: string; result: Status | null; trigger_type: string; mode: string; config_version: number | null; n_pass: number; n_warning: number; n_fail: number; n_error: number; n_skipped: number; n_expected: number; pass_rate: number | null }
export interface Overview extends Envelope { latest: Summary; trend: TrendRow[]; last_success: { run: string | null; datasets: Record<string, string> }; has_runs: boolean }

export interface JobRun { job_id: number; run_id: number; start_time: number | null; end_time: number | null; life_cycle_state: string | null; result_state: string | null; state_message: string | null; run_page_url: string | null; parameters: Record<string, string> }
export interface RunRequest { request_id: number; job_kind: string; job_run_id: number; parameters: Record<string, string>; requested_by: string; requested_at: string; life_cycle_state: string | null; result_state: string | null; ingested_at: string | null }
export interface JobsStatus { recon: JobRun[]; estate: JobRun[]; requests: RunRequest[]; errors: string[]; active: boolean }

export interface TriageItem {
  triage_id: number; fingerprint: string; dataset_id: string; system_id: string; layer_pair: Pair; check_type: string; rule_id: string;
  severity: string; status: string; owner: string | null; first_seen_run: string; last_seen_run: string; last_check_status: string;
  occurrences: number; engine_root_cause: string | null; root_cause_decision: string; final_root_cause: string | null;
  resolution: string | null; sla_due_at: string | null; acknowledged_at: string | null; resolved_at: string | null; recheck: string | null;
  reminder_level: number; created_at: string; updated_at: string; row_version: number; overdue?: boolean;
  metrics?: Record<string, unknown>; samples?: Sample[];
}
export interface TriageEvent { id: number; triage_id: number; at: string; actor: string; event: string; from_value: string | null; to_value: string | null; comment: string | null }

export interface EntityCol { name: string; type: string; comment: string; required: boolean; choices: string[] }
export interface EntityMeta { name: string; table: string; label: string; comment: string; keys: string[]; columns: EntityCol[] }
export type ConfigRow = Record<string, unknown> & { row_status?: string; row_version?: number; updated_by?: string; updated_at?: string; published_version?: number | null };
export interface ConfigPayload extends Envelope { entities: Record<string, EntityMeta>; rows: Record<string, ConfigRow[]>; published_version: number | null; pending: Record<string, number>; authoring: boolean }
export interface ConfigChange { change_id: number; entity: string; entity_key: string; op: string; payload: Record<string, unknown>; before: Record<string, unknown> | null; status: string; reason: string; requested_by: string; requested_at: string; reviewed_by: string | null; reviewed_at: string | null; review_reason: string | null; override_reason: string | null; published_version: number | null; source: string; source_ref: string | null }
export interface Publication { version: number; published_by: string; published_at: string; change_ids: number[]; checksum: string; row_counts: Record<string, number>; notes: string; status: string }
export interface OnboardingRequest { request_id: number; dataset_id: string; system_id: string; business_name: string | null; payload: Record<string, unknown>; proposal: { columns: Record<string, unknown>[]; unmatched: Record<string, string[]>; notes: string[] } | null; status: string; requested_by: string; requested_at: string; reviewed_by: string | null; review_reason: string | null; change_ids: number[]; published_version: number | null }
export interface Notification { id: number; created_at: string; kind: string; severity: string | null; channel: string; recipient: string; subject: string; body: string | null; status: string; attempts: number; last_error: string | null; sent_at: string | null; ref_type: string | null; ref_id: string | null }
export interface Catalogue { layers: string[]; pairs: { code: Pair; left: string; right: string | null; label: string; task_key: string; hops: string[] }[]; check_types: { code: string; label: string; pairs: Pair[]; measures: string; description: string }[]; expected_kinds: { code: string; label: string; required_params: string[]; description: string }[]; transforms: { code: string; template: string; description: string }[]; statuses: string[]; severities: string[]; grading: string }
