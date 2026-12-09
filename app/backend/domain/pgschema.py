"""Lakebase (Postgres) schema of the app — operational state only (the analytical results live in Delta).

Registered as additive migrations (backend.core.migrations) and applied at startup by the app service principal, so
the SP creates and owns the schema. Config tables are generated from the same entity definitions as the Delta
copies (recon.config.ENTITIES) plus governance columns.
"""
from __future__ import annotations

from recon.config import ENTITIES, ENTITY_ORDER

from backend.core import migrations

ROLES = ("RECON_ADMIN", "DATA_STEWARD", "DATA_ENGINEER", "SOURCE_OWNER", "VIEWER")
PG_TYPE = {"str": "TEXT", "int": "INTEGER", "float": "DOUBLE PRECISION", "bool": "BOOLEAN", "json": "TEXT"}

TABLE_COMMENTS: dict[str, str] = {
    "app_admin": "App administrators granted inside the app (bootstrap admins come from the deployment).",
    "app_user_role": "Role grants (RECON_ADMIN, DATA_STEWARD, DATA_ENGINEER, SOURCE_OWNER, VIEWER) per user.",
    "access_audit": "Audit trail of every admin / role grant and revoke.",
    "config_change": "Configuration change requests: DRAFT → SUBMITTED → APPROVED/REJECTED → PUBLISHED, with before/after.",
    "config_publication": "Every configuration version published to the Delta copy the engine reads.",
    "onboarding_request": "Requests to onboard a new source table (discovered mapping, approval, generated config).",
    "run_request": "Reconciliation / estate job runs triggered from the app (who, parameters, state).",
    "run_summary": "Per-run summary ingested from Delta after each job run (fast dashboard reads).",
    "triage_item": "Failed reconciliation checks under triage: owner, status, SLA, engine vs human root cause.",
    "triage_event": "History of every triage action (ack, assign, status, comment, root-cause decision, recheck).",
    "notification_outbox": "Notification outbox: Teams / email / in-app messages and their delivery status.",
    "alert_route": "Which channel and recipient each alert severity is routed to.",
    "app_setting": "Tunable app settings (SLA hours, triage threshold).",
}
for _name in ENTITY_ORDER:
    _e = ENTITIES[_name]
    TABLE_COMMENTS[_e.table] = f"Authoring copy of the reconciliation metadata — {_e.label}. {_e.comment}"


def _cfg_ddl() -> str:
    out = []
    for name in ENTITY_ORDER:
        e = ENTITIES[name]
        cols = [f"{c.name} {PG_TYPE[c.type]}" + (" NOT NULL" if c.name in e.keys else "") for c in e.columns]
        cols += ["row_status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (row_status IN ('ACTIVE','RETIRED'))",
                 "row_version INTEGER NOT NULL DEFAULT 1", "updated_by TEXT", "updated_at TIMESTAMPTZ NOT NULL DEFAULT now()",
                 "published_version INTEGER", f"PRIMARY KEY ({', '.join(e.keys)})"]
        out.append(f"CREATE TABLE IF NOT EXISTS {{app_schema}}.{e.table} (\n  " + ",\n  ".join(cols) + "\n);")
    return "\n".join(out)


_ROLE_CHECK = ", ".join(f"'{r}'" for r in ROLES)

migrations.register("recon_0001_access", f"""
CREATE TABLE IF NOT EXISTS {{app_schema}}.app_admin (
  email TEXT PRIMARY KEY, granted_by TEXT NOT NULL, granted_at TIMESTAMPTZ NOT NULL DEFAULT now(), reason TEXT,
  revoked_at TIMESTAMPTZ, revoked_by TEXT);
CREATE TABLE IF NOT EXISTS {{app_schema}}.app_user_role (
  id BIGSERIAL PRIMARY KEY, email TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ({_ROLE_CHECK})),
  granted_by TEXT NOT NULL, granted_at TIMESTAMPTZ NOT NULL DEFAULT now(), reason TEXT,
  revoked_at TIMESTAMPTZ, revoked_by TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS app_user_role_active ON {{app_schema}}.app_user_role (email, role)
  WHERE revoked_at IS NULL;
CREATE TABLE IF NOT EXISTS {{app_schema}}.access_audit (
  id BIGSERIAL PRIMARY KEY, at TIMESTAMPTZ NOT NULL DEFAULT now(), actor TEXT NOT NULL, action TEXT NOT NULL,
  target_email TEXT NOT NULL, role TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS {{app_schema}}.app_setting (
  key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_by TEXT, updated_at TIMESTAMPTZ NOT NULL DEFAULT now());
""")

migrations.register("recon_0002_config", _cfg_ddl() + """
CREATE TABLE IF NOT EXISTS {app_schema}.config_change (
  change_id BIGSERIAL PRIMARY KEY, entity TEXT NOT NULL, entity_key TEXT NOT NULL,
  op TEXT NOT NULL CHECK (op IN ('UPSERT','RETIRE')), payload JSONB NOT NULL, before JSONB,
  status TEXT NOT NULL CHECK (status IN ('DRAFT','SUBMITTED','APPROVED','REJECTED','PUBLISHED','WITHDRAWN')),
  reason TEXT NOT NULL, requested_by TEXT NOT NULL, requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  submitted_at TIMESTAMPTZ, reviewed_by TEXT, reviewed_at TIMESTAMPTZ, review_reason TEXT, override_reason TEXT,
  applied_at TIMESTAMPTZ, published_version INTEGER, base_row_version INTEGER,
  source TEXT NOT NULL DEFAULT 'MANUAL' CHECK (source IN ('MANUAL','ONBOARDING','TRIAGE','SEED')), source_ref TEXT);
CREATE INDEX IF NOT EXISTS config_change_status ON {app_schema}.config_change (status);
CREATE UNIQUE INDEX IF NOT EXISTS config_change_one_open ON {app_schema}.config_change (entity, entity_key)
  WHERE status IN ('DRAFT','SUBMITTED');
CREATE TABLE IF NOT EXISTS {app_schema}.config_publication (
  version INTEGER PRIMARY KEY, published_by TEXT NOT NULL, published_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  change_ids BIGINT[] NOT NULL DEFAULT '{}', checksum TEXT, row_counts JSONB, notes TEXT,
  status TEXT NOT NULL CHECK (status IN ('PUBLISHED','FAILED','ADOPTED')), error TEXT);
CREATE TABLE IF NOT EXISTS {app_schema}.onboarding_request (
  request_id BIGSERIAL PRIMARY KEY, dataset_id TEXT NOT NULL, system_id TEXT NOT NULL, business_name TEXT,
  payload JSONB NOT NULL, proposal JSONB,
  status TEXT NOT NULL CHECK (status IN ('DRAFT','SUBMITTED','APPROVED','REJECTED','ONBOARDED','WITHDRAWN')),
  requested_by TEXT NOT NULL, requested_at TIMESTAMPTZ NOT NULL DEFAULT now(), submitted_at TIMESTAMPTZ,
  reviewed_by TEXT, reviewed_at TIMESTAMPTZ, review_reason TEXT, override_reason TEXT,
  change_ids BIGINT[] NOT NULL DEFAULT '{}', published_version INTEGER, notes TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS onboarding_one_open ON {app_schema}.onboarding_request (dataset_id)
  WHERE status IN ('DRAFT','SUBMITTED','APPROVED');
""")

migrations.register("recon_0003_runs_triage_outbox", """
CREATE TABLE IF NOT EXISTS {app_schema}.run_request (
  request_id BIGSERIAL PRIMARY KEY, job_kind TEXT NOT NULL CHECK (job_kind IN ('RECON','ESTATE')),
  job_id BIGINT, job_run_id BIGINT UNIQUE, parameters JSONB NOT NULL DEFAULT '{}', requested_by TEXT NOT NULL,
  requested_at TIMESTAMPTZ NOT NULL DEFAULT now(), life_cycle_state TEXT, result_state TEXT, state_message TEXT,
  finished_at TIMESTAMPTZ, ingested_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS {app_schema}.run_summary (
  run_id TEXT PRIMARY KEY, job_run_id BIGINT, started_at TIMESTAMPTZ, ended_at TIMESTAMPTZ, status TEXT, result TEXT,
  trigger_type TEXT, requested_by TEXT, mode TEXT, config_version INTEGER, counts JSONB NOT NULL DEFAULT '{}',
  summary JSONB NOT NULL DEFAULT '{}', ingested_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS {app_schema}.triage_item (
  triage_id BIGSERIAL PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, dataset_id TEXT NOT NULL, system_id TEXT,
  layer_pair TEXT NOT NULL, check_type TEXT NOT NULL, rule_id TEXT, severity TEXT,
  status TEXT NOT NULL CHECK (status IN ('OPEN','ACKNOWLEDGED','IN_PROGRESS','RESOLVED','ACCEPTED_EXPECTED')),
  owner TEXT, first_seen_run TEXT, last_seen_run TEXT, last_check_status TEXT, occurrences INTEGER NOT NULL DEFAULT 1,
  engine_root_cause TEXT,
  root_cause_decision TEXT NOT NULL DEFAULT 'PENDING' CHECK (root_cause_decision IN ('PENDING','APPROVED','OVERRIDDEN','REJECTED')),
  final_root_cause TEXT, resolution TEXT, metrics JSONB, samples JSONB, sla_due_at TIMESTAMPTZ,
  acknowledged_at TIMESTAMPTZ, resolved_at TIMESTAMPTZ, recheck TEXT, reminder_level INTEGER NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  row_version INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS triage_item_status ON {app_schema}.triage_item (status);
CREATE TABLE IF NOT EXISTS {app_schema}.triage_event (
  id BIGSERIAL PRIMARY KEY, triage_id BIGINT NOT NULL REFERENCES {app_schema}.triage_item (triage_id) ON DELETE CASCADE,
  at TIMESTAMPTZ NOT NULL DEFAULT now(), actor TEXT NOT NULL, event TEXT NOT NULL, from_value TEXT, to_value TEXT,
  comment TEXT);
CREATE TABLE IF NOT EXISTS {app_schema}.notification_outbox (
  id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), kind TEXT NOT NULL, severity TEXT,
  channel TEXT NOT NULL CHECK (channel IN ('TEAMS','EMAIL','IN_APP')), recipient TEXT NOT NULL, subject TEXT NOT NULL,
  body TEXT, payload JSONB NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','SENT','SIMULATED','FAILED')),
  attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, sent_at TIMESTAMPTZ, dedupe_key TEXT UNIQUE, ref_type TEXT,
  ref_id TEXT);
CREATE TABLE IF NOT EXISTS {app_schema}.alert_route (
  route_id BIGSERIAL PRIMARY KEY, severity TEXT NOT NULL, channel TEXT NOT NULL CHECK (channel IN ('TEAMS','EMAIL','IN_APP')),
  recipient TEXT NOT NULL, active BOOLEAN NOT NULL DEFAULT true, UNIQUE (severity, channel, recipient));
""")


def comments_sql() -> str:
    from psycopg import sql as pgsql

    parts = []
    for table, comment in TABLE_COMMENTS.items():
        parts.append(f"COMMENT ON TABLE {{app_schema}}.{table} IS "
                     f"{pgsql.Literal(comment).as_string(None)};")
    return "\n".join(parts)


migrations.register("recon_0004_comments", comments_sql())

REQUIRED_OBJECTS = ["app_user_role_active", "config_change_one_open", "onboarding_one_open", "triage_item_fingerprint_key",
                    "notification_outbox_dedupe_key_key"]
PG_TABLES = list(TABLE_COMMENTS)
