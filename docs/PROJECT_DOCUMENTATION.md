# Stryker UC11 — Generic End-to-End Data Reconciliation Framework · Project documentation

> Requirement: *"Build a generic, scalable, metadata-driven, reusable Data Reconciliation and Validation Framework … Source →
> Landing/Raw → Bronze → Silver … SAP, Salesforce, Oracle, JDE, ADLS … without source-specific code changes"* (UC11, §1–§9).
> This document covers every §8 deliverable: architecture, technical design, metadata design with sample rows, code
> walkthrough, validation rules, execution framework, results storage, dashboard design + SQL, performance
> optimisation, implementation guide and testing strategy.

## 0. Requirement → implementation map

| Requirement | Where it lives |
|---|---|
| §1 Reconciliation Source↔Landing, Landing↔Bronze, Bronze↔Silver, Source↔Silver | 4 layer-pair tasks of the Workflows job + `recon/engine.py`; plus a Silver data-quality unit |
| §1 counts, schema, column names incl. case, data types, missing/additional columns, missing/additional/rejected records, nulls, unexpected transformations | checks `ROW_COUNT`, `SCHEMA` (CASE_ONLY / MISSING / ADDITIONAL), `DATA_TYPE`, `KEY_RECON` (+ reject object), `NULL_PROFILE`, `COLUMN_VALUE` |
| §2 duplicates on configurable primary/business keys, exact duplicates, counts + affected records, per-table rules | `DUPLICATE_EXACT`, `DUPLICATE_KEY` (`params.key_type = PRIMARY \| BUSINESS` or `params.columns`), samples, dataset overrides |
| §3 key-based compare, column-level compare, missing/mismatched, hash for large data, transformation logic, full + incremental, legitimate transformations / filters / dedupe / CDC | `KEY_RECON`, `COLUMN_VALUE`, `HASH_RECON` (bucketed SHA-256), per-layer normalisation transforms, windows (`recon/window.py`), expected-difference rules (`FILTER`, `DEDUPE`, `CDC_DELETE`, `REJECTS`, `IGNORE_COLUMNS`) |
| §4 metadata-driven, auto-identify sources/targets, configurable rules + thresholds, onboarding without code | 6 config entities (`recon/config.py`), authored in Lakebase with approval, published to Delta; onboarding wizard with schema discovery and auto-mapping — proven live with `ADLS.PRICE_LIST` |
| §5 workflow, scheduled + on-demand, tracking by source/table/layer/date, failure details, retries, exception handling, alerting, history | Serverless job `stryker-uc11-data-recon-run` (PAUSED daily schedule + app trigger), `recon_run` / `recon_check_result` / `recon_failure_detail` / `recon_audit` / `recon_alert`, per-dataset retries + task retries, notification outbox |
| §6 dashboard: Pass/Fail/Warning, source & table results, counts per layer, count mismatches, schema/type mismatches, Silver duplicates, missing/mismatched, trends, failures + exceptions, last successful timestamp, drill-down source→table→column→record | In-app Reconciliation Dashboard + Results Explorer + Dataset detail; AI/BI dashboard `stryker-uc11-data-recon · Reconciliation dashboard` (2 pages) |
| §7 Databricks + PySpark/Spark SQL + Delta + UC + Workflows + SQL dashboards; minimise full scans | everything runs on serverless; window predicates prune on liquid-clustered `_batch_id`; hash buckets limit row-level joins |
| §9 schema evolution, type changes, legit count differences, batch ids / ingestion timestamps / watermarks, root cause | `SCHEMA`/`DATA_TYPE` findings, expected rules, in-flight exclusion, batch control log + watermarks, `recon/rootcause.py` |

**Cloud note.** The requirement names Azure Databricks; this workspace runs on AWS. The framework is cloud-agnostic: it
uses only Unity Catalog, Delta, serverless jobs and the SQL warehouse. ADLS Gen2 file drops are simulated with a UC
Volume (`/Volumes/<catalog>/stryker_uc11_src_adls/landing_zone/...`); on Azure the same `FILES` layer object would point
at an external volume / external location over `abfss://`. SAP/Salesforce/Oracle/JDE are simulated as UC schemas (in
production they would be the ingested source extracts, Lakehouse Federation foreign catalogs, or Lakeflow Connect
targets) — the engine only ever needs a readable object name.

## 1. High-level architecture

```
 Systems of record (outside)            Databricks (Unity Catalog governs every object)
 ┌──────────────┐                      ┌─────────────────────────────────────────────────────────────────────────┐
 │ SAP ECC VBAP │──┐                   │  SOURCE (simulated)   LANDING/RAW          BRONZE             SILVER     │
 │ Salesforce   │──┼──simulated copy──▶│  stryker_uc11_src_*  stryker_uc11_landing stryker_uc11_bronze stryker_..│
 │ Oracle AR    │──┤                   │       │  extract ──▶     │  type+append ──▶  │ conform+CDC ──▶ │         │
 │ JDE F4211    │──┘                   │       └────────────┬─────┴───────────┬──────┴────────┬────────┘         │
 │ ADLS drops   │──files in a UC Volume▶ ...                 │ compare 4 pairs + Silver DQ     │                  │
 └──────────────┘                      │            ┌─────────▼───────────────────────────────▼──────┐          │
                                       │            │ Workflows job  stryker-uc11-data-recon-run       │          │
                                       │ published  │ prepare → SRC_LND | LND_BRZ | BRZ_SLV | SRC_SLV  │          │
                                       │ cfg_* v N ─▶ | SLV_DQ (parallel) → summarize_alert            │          │
                                       │            └─────────┬──────────────────────────────────────┘          │
                                       │   recon_run · recon_check_result · recon_failure_detail · recon_audit  │
                                       │   recon_alert · recon_watermark · views v_*  (stryker_uc11_data_recon)  │
                                       │          │ SQL warehouse                         │                      │
                                       │   ┌──────▼──────────────┐   publish (versioned) ┌▼───────────────────┐ │
                                       │   │ Databricks App       │◀────────────────────▶│ Lakebase Postgres   │ │
                                       │   │ dashboards · drill-  │  authoring, approvals │ stryker_uc11_data_  │ │
                                       │   │ down · config · triage│  triage, outbox      │ recon (app SP owns) │ │
                                       │   └──────────────────────┘                       └────────────────────┘ │
                                       │   AI/BI dashboard over the v_* views                                    │
                                       └─────────────────────────────────────────────────────────────────────────┘
```

The app's **How It Works** page draws the same flow with animated lanes and a "Where it runs" panel of deep links.

## 2. Detailed technical design

### 2.1 Components

| Component | Technology | Responsibility |
|---|---|---|
| Reconciliation engine (`recon/`) | PySpark (Spark Connect on serverless) | generic layer loading, canonical projection, windows, expected rules, checks, grading, root cause |
| Workflows job `stryker-uc11-data-recon-run` | serverless Lakeflow Job, env v3, PERFORMANCE_OPTIMIZED | DAG of 7 tasks, retries, schedule (PAUSED), on-demand runs from the app |
| Estate job `stryker-uc11-data-recon-estate` | serverless job | (re)builds the simulated estate for scenario `day1` / `day2` |
| Framework schema `stryker_uc11_data_recon` | Delta + UC | published config (`cfg_*`), results, audit, alerts, watermarks, views, test oracle |
| App `stryker-uc11-data-recon` | FastAPI + React 19 (monolith) | results, drill-down, config authoring with approval, onboarding, triage, notifications, roles |
| Lakebase schema `stryker_uc11_data_recon` | Postgres (psycopg 3 pool, OAuth tokens) | operational state: authoring copy, change requests, publications, onboarding, triage, outbox, roles, run mirror |
| AI/BI dashboard | Lakeview (bundle resource) | Databricks SQL dashboard with the §6 KPIs over the `v_*` views |

### 2.2 One reconciliation unit (dataset × layer pair)

1. **Load** both layer objects (`TABLE` = UC table, `FILES` = Volume folder read with `file_format` / `file_options`;
   `row_filter` scopes it).
2. **Canonical projection**: every mapped column becomes `try_cast(<transform>(<physical column>) AS <canonical_type>)`
   under its canonical name; technical aliases `_batch` (batch column), `_wm` (watermark column + transform),
   `_op` (CDC operation), `_ord` (ordering column). A mapped column that is physically missing projects as NULL (and the
   SCHEMA check reports it). Spark resolves names case-insensitively, so a case-only rename still flows — the SCHEMA
   check is what flags it.
3. **Window** (`recon/window.py`): `FULL` (no batch control), `SNAPSHOT` (FULL load type → latest batch), `INCREMENTAL`
   (batches newer than this pair's watermark, source by `(wm_from, wm_to]`), `EMPTY` (nothing new → SKIPPED).
   The predicate is `_batch IN (...)` (prunes on the liquid-clustered `_batch_id`) or the `_wm` range.
4. **In-flight exclusion**: source keys whose watermark is after the window's extraction cut-off are excluded from both
   sides and counted (`in_flight_excluded`) — a late change is never a discrepancy.
5. **Expected differences**: LEFT-side rules derive the *expected right side* from the left (FILTER, DEDUPE,
   CDC_DELETE, REJECTS); RIGHT-side rules normalise the right (e.g. collapse a CDC change log in landing). Source↔Silver
   composes the LEFT rules of every hop, so end-to-end reconciliation honours every legitimate transformation; a rule
   whose columns do not exist on a side is recorded as "not applicable" instead of failing.
6. **Checks** run in a fixed order (HASH before COLUMN_VALUE so the column compare can be restricted to differing
   buckets), are graded against the resolved rule's thresholds, and carry metrics, column-level findings, record
   samples and a root-cause sentence.
7. **Retries + isolation**: the unit is retried `max_attempts` times (backoff 5 s × attempt); a check that raises is
   ERROR without hiding the others; a unit that cannot run is ERROR with the exception and traceback.

### 2.3 Data flow of the simulated estate

| Dataset | Source | Landing | Bronze | Silver | Load |
|---|---|---|---|---|---|
| `SAP.VBAP` | `src_sap.vbap` (UPPER ABAP names, leading zeros, DATS) | `landing.sap_vbap` (text, one row per extracted change) | `bronze.sap_vbap` (typed history) | `silver.sales_order_item` (snake_case, latest version) | INCREMENTAL by AEDAT |
| `SFDC.ACCOUNT` | `src_sfdc.account` (PascalCase, soft deletes) | `landing.sfdc_account` (daily snapshots) | `bronze.sfdc_account` | `silver.customer_account` (ISO-2 country, no deleted) | FULL snapshot |
| `ORACLE.AR_INVOICE` | `src_oracle.ra_customer_trx_all` (current state) | `landing.oracle_ra_customer_trx_all` (GoldenGate I/U/D log) | `bronze.oracle_…` (typed log) | `silver.ar_invoice` (CDC applied) | INCREMENTAL by LAST_UPDATE_DATE |
| `JDE.F4211` | `src_jde.f4211` (Julian dates, implied decimals, fixed width) | `landing.jde_f4211` | `bronze.jde_f4211` | `silver.jde_sales_order_line` | INCREMENTAL by batch / SDUPMJ |
| `ADLS.INVENTORY_SNAPSHOT` | CSV files `inventory_snapshot/batch=<id>/` | `landing.adls_inventory_snapshot` + `_rejects` | `bronze.adls_inventory_snapshot` | `silver.inventory_position` (zero stock excluded) | INCREMENTAL by file batch |
| `ADLS.PRICE_LIST` (onboarded live) | Parquet files `price_list/batch=<id>/` | `landing.adls_price_list` | `bronze.adls_price_list` | `silver.price_list` | FULL snapshot |

`landing.batch_control` is the ingestion batch log (dataset, batch, extraction watermark window) the incremental windows
come from.

## 3. Metadata design

Authoring copy in Lakebase (with `row_status`, `row_version`, `updated_by/at`, `published_version`), published copy in
Delta (`cfg_*` + `config_version`), commit marker `cfg_version`. **Every run stores the full config snapshot it executed
in `recon_run.config_snapshot`**, so later publishes never change how an old run is interpreted.

| Entity / table | Key | Purpose | Rows (v2) |
|---|---|---|---|
| `cfg_source_system` | system_id | system, type, connector (UC_TABLE / VOLUME_FILES), naming convention, owner | 5 |
| `cfg_dataset` | dataset_id | business name, domain, criticality, load type, batch control object, hash buckets, sample limit, retries | 6 |
| `cfg_layer_object` | dataset_id, layer | object per layer + batch / watermark / CDC-op / order columns, row filter, technical-column regex | 24 |
| `cfg_column_map` | dataset_id, canonical_name | canonical name/type, PK/BK, nullable, compare, tolerance, and per layer: physical column, expected type, transform | 57 |
| `cfg_rule` | rule_id | check × layer pair, severity, warn/fail thresholds (ABS or PCT), params; `dataset_id='*'` defaults + overrides | 26 |
| `cfg_expected_rule` | expected_id | FILTER / DEDUPE / CDC_DELETE / REJECTS / IGNORE_COLUMNS, side, params, justification | 9 |

Sample rows (from `recon/seed_config.py`):

```text
cfg_source_system  JDE | JD Edwards EnterpriseOne 9.2 | ERP | UC_TABLE | "JDE aliases, Julian dates, implied decimals" | Instruments ERP
cfg_dataset        ORACLE.AR_INVOICE | ORACLE | AR invoices | Finance | CRITICAL | INCREMENTAL | <cat>.stryker_uc11_landing.batch_control | 8 buckets | 5 samples | 2 attempts
cfg_layer_object   ORACLE.AR_INVOICE | LANDING | TABLE | <cat>.stryker_uc11_landing.oracle_ra_customer_trx_all | batch _batch_id | cdc_op OP_TYPE | order OP_TS
cfg_layer_object   ADLS.INVENTORY_SNAPSHOT | SOURCE | FILES | /Volumes/<cat>/stryker_uc11_src_adls/landing_zone/inventory_snapshot | csv {"header":"true"} | batch batch
cfg_column_map     JDE.F4211 | extended_amount | decimal(15,2) | src SDAEXP bigint IMPLIED_DECIMAL_2 | landing SDAEXP string IMPLIED_DECIMAL_2 | bronze SDAEXP bigint IMPLIED_DECIMAL_2 | silver extended_amount decimal(15,2)
cfg_column_map     SFDC.ACCOUNT | billing_country | string | BK | src/landing/bronze BillingCountry COUNTRY_ISO2 | silver billing_country
cfg_rule           R-DQ-BK | * | SLV_DQ | DUPLICATE_KEY | MEDIUM | warn 0 | fail 5 | ABS | {"key_type":"BUSINESS"}
cfg_rule           R-SFDC-LB-COUNT | SFDC.ACCOUNT | LND_BRZ | ROW_COUNT | HIGH | warn 0 | fail 1 | PCT
cfg_expected_rule  E-ORA-CDC | ORACLE.AR_INVOICE | BRZ_SLV | CDC_DELETE | LEFT | {"delete_values":["D"]} | "Silver applies CDC deletes."
cfg_expected_rule  E-ADLS-REJ | ADLS.INVENTORY_SNAPSHOT | SRC_LND | REJECTS | LEFT | {"object":"<cat>.stryker_uc11_landing.adls_inventory_snapshot_rejects","max_reject_pct":8,...}
```

**Rule resolution**: defaults (`dataset_id='*'`) apply to every dataset; a dataset rule with the same
`(layer_pair, check_type, key_type/columns)` overrides it; an inactive override disables the check.
**Validation** (`recon.config.validate`, run by the app before publishing and by the job's prepare task): types and
choices, identifiers, transforms (catalogue or safe `EXPR:` with `{c}`, no DDL/DML/subqueries), predicates,
referential integrity, four layer objects + a primary key mapped in every layer per active dataset, check allowed on
the pair, `fail ≥ warn`.

**Governance (Lakebase)**: edits become `config_change` rows (DRAFT → SUBMITTED → APPROVED → PUBLISHED, before/after
kept, one open change per key enforced by a partial unique index); the approver must not be the requester (an app admin
may override with a reason, recorded); publishing takes an advisory lock, validates the whole configuration, overwrites
the Delta `cfg_*` tables and writes the `cfg_version` marker last with row counts and a SHA-256 checksum.

## 4. Reusable PySpark code (walkthrough)

| Module | Key functions |
|---|---|
| `recon/engine.py` | `read_object` (table / files), `load_layer` (canonical projection + window), `apply_expected` (FILTER / DEDUPE / CDC_DELETE / REJECTS), `anti_join_keys` / `semi_join_keys` (null-safe), `Unit` (shared lazily-computed frames and counts, join-key choice), `check_row_count`, `check_schema`, `check_data_type`, `check_key_recon`, `check_null_profile`, `check_hash_recon`, `check_column_value`, `check_null_check`, `check_duplicates`, `evaluate_unit` (retries, isolation) |
| `recon/store.py` | `Store.ensure` (DDL with comments + views), `load_config` (commit-marker check), `start_run` (MERGE), `append`, `audit`, `watermarks` / `advance_watermarks` (MERGE, monotonic), `finalize_run`, `retention` |
| `recon/tasks/*.py` | `prepare` (DDL, validate config, open run with snapshot), `run_pair --pair X` (windows, thread pool across datasets, results, audit), `summarize` (outcome, alerts, watermarks, retention) |
| `recon/spec.py` · `config.py` · `window.py` · `rootcause.py` · `summary.py` · `publish.py` | pure logic shared with the app and unit-tested offline |

Example — the whole check set is one call per unit:

```python
win = window.resolve(ds.load_type, mode, batch_rows(spark, ds), watermarks.get((ds.dataset_id, "SRC_SLV")))
unit_row, failure_row = evaluate_unit(spark, ds, "SRC_SLV", win, run_id, run_date, "src_vs_silver")
```

## 5. Validation rules

| Check | Pairs | Graded value | Notes |
|---|---|---|---|
| ROW_COUNT | SRC_LND, LND_BRZ, BRZ_SLV, SRC_SLV | \|right − expected right\| | expected right = left after LEFT rules (+ right collapse); reject rate above `max_reject_pct` warns even when expected |
| SCHEMA | SRC_LND, LND_BRZ, BRZ_SLV | findings | CASE_ONLY, MISSING (required = PK or NOT NULL → FAIL, optional → WARNING), ADDITIONAL (schema evolution) via `severity_map`; IGNORE_COLUMNS → EXPECTED |
| DATA_TYPE | SRC_LND, LND_BRZ, BRZ_SLV | findings | WIDENING (int→bigint, decimal(p)→decimal(p'≥p), float→double, date→timestamp) → WARNING; INCOMPATIBLE (decimal→double/bigint, scale change, narrowing) → FAIL |
| KEY_RECON | 4 pairs | missing + additional keys | null-safe anti-joins both ways; rejected records reported; additional keys that an expected rule removed on the left are flagged ("filter not applied") |
| NULL_PROFILE | LND_BRZ, BRZ_SLV (SRC_SLV optional) | values that became NULL | per column, on the key join |
| HASH_RECON | LND_BRZ, BRZ_SLV, SRC_SLV | rows with differing / missing hash or duplicated keys | SHA-256 of normalised compare columns; xxhash64 buckets; drill only into differing buckets |
| COLUMN_VALUE | LND_BRZ, BRZ_SLV, SRC_SLV | rows with ≥ 1 mismatching column | numeric tolerance; `use_hash_prefilter` restricts to differing buckets; value-pattern root cause |
| NULL_CHECK | SLV_DQ | NULL cells in NOT NULL columns | |
| DUPLICATE_EXACT | SLV_DQ | surplus identical rows | groups on every canonical column |
| DUPLICATE_KEY | SLV_DQ | surplus rows per key | PRIMARY / BUSINESS / explicit columns; samples list the colliding source ids and batches |

Grading: `observed > fail → FAIL; observed > warn → WARNING; else PASS` (observed in rows/findings or % of left rows).
Classification per check: `MATCH`, `EXPECTED_DIFFERENCE` (raw difference fully explained by expected rules),
`DISCREPANCY`, `NOT_EVALUATED`. Unit status = worst check; run result = worst unit.

**Normalisation transforms** (expected transformations validated by comparison): `NONE`, `TRIM`, `UPPER_TRIM`,
`LOWER_TRIM`, `LTRIM_ZEROS`, `TO_DECIMAL_2/3`, `IMPLIED_DECIMAL_2`, `JDE_LINE_NUMBER`, `JDE_JULIAN_TO_DATE`, `TO_DATE`,
`TO_DATE_YYYYMMDD`, `TO_TIMESTAMP`, `BOOL_FLAG`, `COUNTRY_ISO2`, `TO_STRING`, or `EXPR:<scalar Spark SQL with {c}>`.

**Root cause** (`recon/rootcause.py`) is deterministic and explainable: it names the pair, the numbers, the rules that
explained part of the gap and the likely cause; value mismatches are pattern-analysed (constant ratio → decimal-scale
error, sub-unit differences → rounding, case-only, whitespace, values that became NULL, constant offset, sign flip,
date shift). Stewards approve / override / reject it in triage.

## 6. Execution framework

```
prepare ──▶ src_vs_landing  ┐
        ├─▶ landing_vs_bronze│
        ├─▶ bronze_vs_silver ├──▶ summarize_alert (run_if ALL_DONE)
        ├─▶ src_vs_silver    │
        └─▶ silver_quality   ┘
```

* Job parameters: `mode` (auto | full), `datasets` (* or list), `trigger_type`, `requested_by`, `retention_runs`; run id
  = `{{job.run_id}}`. Schedule: daily 06:30 UTC, **PAUSED** in this demo workspace; on-demand runs from the app (the app
  service principal holds `CAN_MANAGE_RUN`), `max_concurrent_runs: 1` with queueing.
* Retries: every task `max_retries: 1` (15 s); inside a task each dataset is retried `max_attempts` (config) with
  backoff, and datasets run in a thread pool (Spark Connect is thread-safe), isolated from each other.
* Exception handling: a failing check → ERROR check; a failing unit → ERROR unit with exception + traceback; a pair task
  whose datasets all fail raises (task FAILED); `summarize_alert` still runs (ALL_DONE) and marks the run PARTIAL /
  FAILED and raises a run-level alert. Invalid published config fails `prepare` fast with the validation messages.
* Alerting: `recon_alert` rows for failed CRITICAL/HIGH checks or failing CRITICAL/HIGH datasets; the app ingests every
  finished run (Jobs API poll, no warehouse polling), creates/reopens triage items, and routes alert notifications
  only for *new or reopened* failures (no alert storms) — Teams Adaptive Card / SMTP adapters, SIMULATED when not
  configured. SLA reminders (at due) and escalations (2× SLA) are computed from item age (CRITICAL 4 h, HIGH 24 h,
  MEDIUM 72 h, LOW 120 h).

## 7. Results storage

| Table | Grain | Notes |
|---|---|---|
| `recon_run` | run | trigger, requester, mode, config version + **config snapshot**, timings, execution status, result, counts. Full history (≤ 100). |
| `recon_check_result` | run × dataset × layer pair | window, counts (window + whole object), nested `checks` array with column-level `findings`. Latest `retention_runs` runs. |
| `recon_failure_detail` | run × dataset × layer pair | nested record samples (bounded by `sample_limit`). |
| `recon_audit` | run × task | start/end, datasets ok/error, retries, message (12 runs). |
| `recon_alert` | run × unit | alerts raised (10 runs). |
| `recon_watermark` | dataset × pair | last reconciled batch + extraction watermark (monotonic MERGE). |
| `demo_planted_defect` | defect | the test oracle. |

Views: `v_check_result` (flattened checks), `v_findings` (column level), `v_failure_samples` (record level),
`v_layer_counts`, `v_run_trend`, `v_latest_unit`, `v_last_success`. All tables carry table + column COMMENTs and are
liquid-clustered (`run_date`, `dataset_id`); Change Data Feed is on.

**Why nested at unit grain**: a run evaluates ~130 checks; storing them nested per dataset × pair (25–30 rows per run)
keeps every physical table within this demo workspace's 100-row-per-table cap while the views give the flat check /
finding / sample grain. Production would keep the same layout partitioned by `run_date` with a longer retention.

## 8. Dashboard design

**In-app** (React): *Reconciliation Dashboard* (overall status hero, KPIs incl. pass rate, expected differences and last
successful run, source tiles, dataset × layer-pair status matrix, record counts per layer + unexplained mismatch table,
trend chart, failed validations with root cause, schema/type diffs, Silver duplicates, missing/mismatched records);
*Results Explorer* (run selector, source/status/search filters, source → dataset → pair → check → findings → samples);
*Dataset detail* (layer lineage with counts and unexplained deltas, pair × check matrix, check details, column mapping
across layers, expected rules, history); *Runs & History* (runs, task audit, alerts, jobs, planted-defect oracle,
watermarks).

**AI/BI dashboard** (bundle resource, generated by `dashboards/build_dashboard.py`, bare table names +
`dataset_catalog/schema`): page *Overview* — title, source-system filter, counters (failed, warnings, passed, expected
differences), status by source, status by layer pair, record counts per layer per dataset, count-mismatch table, run
trend, last successful reconciliation, failed validations; page *Drill-down* — schema/type mismatches (column level),
Silver duplicates, missing/additional/rejected/mismatched records (chart + table), record-level samples.
Representative dataset SQL:

```sql
-- latest run's checks (counters, status charts, failures)
SELECT c.*, CASE WHEN c.status = 'FAIL' THEN 1 ELSE 0 END AS is_fail
FROM v_check_result c WHERE c.run_id = (SELECT run_id FROM recon_run WHERE status <> 'RUNNING' ORDER BY started_at DESC LIMIT 1);
-- record counts across the four layers
SELECT dataset_id, system_id, layer, rows FROM (SELECT dataset_id, system_id,
  stack(4, '1 Source', 1, source_rows, '2 Landing', 2, landing_rows, '3 Bronze', 3, bronze_rows, '4 Silver', 4, silver_rows)
  AS (layer, layer_order, rows) FROM v_layer_counts WHERE run_id = <latest>);
-- Silver duplicates
SELECT dataset_id, check_type, get_json_object(metrics_json, '$.key_type') AS key_type,
  CAST(get_json_object(metrics_json, '$.surplus_rows') AS INT) AS surplus_rows FROM v_check_result
WHERE run_id = <latest> AND check_type IN ('DUPLICATE_EXACT', 'DUPLICATE_KEY');
-- trend / last success
SELECT * FROM v_run_trend;  SELECT * FROM v_last_success;
```

## 9. Performance optimisation (millions → billions of rows)

1. **Windows instead of full scans**: incremental runs read only new batches (`_batch IN (…)` on liquid-clustered
   `_batch_id` → file skipping) and the matching source watermark range; FULL datasets read only the latest snapshot.
   A periodic `mode=full` run catches anything an incremental window cannot see (documented trade-off).
2. **Bucketed hash reconciliation**: per side, `N` bucket aggregates of (count, two 32-bit hash-sums); only differing
   buckets are drilled into at row level (`drilldown_pct` is reported, e.g. 19–56% here, typically < 1% at scale) and
   COLUMN_VALUE reuses the differing-bucket list. Increase `hash_buckets` per dataset for very large tables.
3. **Counts and keys on projected frames** (only canonical columns are read; Delta column pruning), null-safe anti-joins
   on keys only, distinct key sets; aggregations computed in one pass per check (all columns at once).
4. **Parallelism**: the five pair tasks run concurrently; datasets run concurrently inside a task (thread pool);
   PERFORMANCE_OPTIMIZED serverless for interactive runs (switch to STANDARD for nightly batch).
5. **No caching / RDDs** (serverless-safe); `try_cast` keeps bad values as NULL findings instead of aborting a scan.
6. **Bounded outputs**: samples capped per check, findings capped at 50, nested results per unit, retention.
7. For billions of rows: partition/cluster landing/bronze/silver by ingestion date + batch, keep the batch control log
   accurate, raise `hash_buckets` (e.g. 4096), and schedule full reconciliations weekly.

## 10. Implementation guide

1. Prerequisites: Databricks CLI ≥ 0.29x with profile `fevm-serverless-stable-bico5u`, the shared Lakebase project
   `stryker-demo`, a SQL warehouse, `uv`, Node 22.
2. `scripts/deploy.sh` — builds the UI and vendors the pure engine into `app/recon`, deploys the bundle (2 jobs,
   dashboard, app), builds the day-1 estate and the bootstrap config if missing, deploys/starts the app and grants the
   app service principal (USE CATALOG; USE SCHEMA + SELECT on every `stryker_uc11_*` schema; MODIFY only on `cfg_*`;
   READ VOLUME on the landing zone). The app migrates its Lakebase schema, seeds the authoring copy and adopts the
   published version on first start. `scripts/deploy.sh --code-only` redeploys code only.
3. Run: app → *Run reconciliation* (or the job's *Run now*); simulate the next load in *Admin & Demo* (day2).
4. **Onboard a table** (no code): *Onboard a Table* → fill the dataset and the four objects → *Discover* (reads
   `information_schema` / `read_files`) → adjust the proposed mapping → *Submit* → a steward *Approve & publish* →
   run. Rules default from `'*'`; add overrides or expected differences in *Metadata & Rules*.
5. Add a new **source system**: add a `cfg_source_system` row (change request) — the engine needs only object names.

## 11. Testing strategy

| Layer | What | How |
|---|---|---|
| Pure engine logic | transforms, type compatibility, grading, windows, config validation + rule resolution, root-cause patterns, publish SQL, alert rule | `tests/test_spec.py`, `test_config.py`, `test_window.py`, `test_rootcause.py`, `test_publish_store.py` |
| Simulated estate | deterministic, ≤ 100 rows, every planted defect really present | `tests/test_estate.py` |
| API contract (fakes) | every read endpoint answers 200 + labelled synthetic when Lakebase and the warehouse fail; writes 400/403/404/409/503; view-as is admin-only; kiosk mode | `tests/test_api.py` |
| Domain rules | four-eyes, role hierarchy, onboarding auto-mapping, summary shape, ER domains/relationships/architecture validated against the real table declarations, vendored engine in sync | `tests/test_domain.py`, `test_vendored.py` |
| UI | How It Works, Dashboard (KPIs, matrix, degraded pill, viewer cannot run), Results drill-down, Triage drawer + ack with row version, Change requests four-eyes; ER explorer levels / export / adapter / layout | `frontend` vitest |
| Engine on real data | the **planted-defect oracle**: every planted discrepancy must be reported with its expected status | `/api/planted`, Runs page |
| Deployed app | live API workflow (config change → four-eyes → approve; onboarding → publish; estate load; runs; triage) and Playwright smoke of every page with screenshots | `scripts/live_demo.py`, `tests/e2e/smoke.py` |

## 12. Roles, governance and notifications

Roles: **Recon admin** (roles, demo loads, everything) › **Data steward** (approve changes & onboarding, publish,
decide root causes, accept expected differences) › **Data engineer** (draft config, onboarding requests, trigger runs,
work triage) › **Source owner** (acknowledge / comment) › **Viewer**. The deployer is the bootstrap admin from the
deployment identity (`RECON_PLATFORM_ADMINS` = `${workspace.current_user.userName}`), more roles are granted in the app
(audited, last-admin guard). Admins can **View as role** (header `X-View-As-Role`, ignored for non-admins).
Optimistic concurrency (`row_version`) protects triage edits (409 on a stale write).

## 13. Simulated estate & planted defects

See `estate/generate.py` (`PLANTED`) and the `demo_planted_defect` table — 21 labelled defects across all five systems
plus the onboarded price list: missing extracted lines, rounding, schema evolution, case-only column name, float money,
nulls from a failed lookup, business-key duplicates, CDC log collapse, exact duplicates, missing optional column,
implied-decimal scale error, rejects above tolerance, legitimate filters (soft deletes, zero stock), and a missing
price row found right after onboarding. Day 2 adds an incremental batch, a CDC delete, a new SAP column, two late
(in-flight) SAP changes and fixes the Salesforce landing column casing.

## 14. Test results & acceptance evidence (2026-12-09)

**Offline**: `pytest tests` → **85 passed**; `frontend: vitest run` → **33 passed (5 files)**; `tsc --noEmit` clean;
`grep -rn "TODO|FIXME|mock"` over app/engine/estate/scripts code (test files excluded) → 0 matches.

**Deployed app**: `databricks apps get stryker-uc11-data-recon` → app RUNNING, compute ACTIVE, active deployment
SUCCEEDED. `GET /` → 200 text/html; every `/api/*` the UI calls → 200 with `source` = `lakebase` or `warehouse`.

**Workflow runs (all triggered from the app, `trigger_type = ON_DEMAND`)**

| Run | Estate / config | Mode → windows | Checks | PASS | WARNING | FAIL | ERROR | Expected diffs | Duration |
|---|---|---|---|---|---|---|---|---|---|
| 761578750659912 | day 1 · config v1 (5 datasets) | auto → FULL / SNAPSHOT (first run) | 110 | 84 | 7 | 19 | 0 | 8 | 150 s |
| 292039499827982 | day 2 · config v2 (6 datasets) | auto → INCREMENTAL B20261209 / SNAPSHOT | 132 | 116 | 4 | 12 | 0 | 9 | 137 s |
| 911146447921474 | day 2 · config v2 | full → FULL / SNAPSHOT | 132 | 103 | 6 | 23 | 0 | 9 | 120 s |

Between run 1 and run 2: (a) a config change request (reject tolerance 5 % → 8 %) was raised as Data engineer, a
self-approval was refused (`409 four_eyes`) and approved with an admin override reason; (b) **zero-code onboarding**:
`ADLS.PRICE_LIST` (Parquet files) — discover (SOURCE 8 / LANDING 10 / BRONZE 9 / SILVER 9 columns) → proposed 7-column
mapping → request #1 → approved + published as **config v2** (12 generated change requests #2–#13, `cfg_dataset` 5 → 6,
`cfg_column_map` 50 → 57, `cfg_layer_object` 20 → 24); (c) estate day 2 loaded from the app. Run 2 reconciled the new
dataset with no code change and found its planted missing price row (`PL-01`, BRZ_SLV KEY_RECON FAIL).

**Planted-defect oracle**: `/api/planted` → **21 / 21 detected** with the expected status (day-1 defects judged on the
first full comparison, day-2 / onboarding defects on the latest).

**Workflow evidence in Lakebase**: triage item #30 (SAP.VBAP SRC_LND KEY_RECON): CREATED (engine) → ACKNOWLEDGED (source
owner) → ASSIGN → COMMENT → ROOT_CAUSE PENDING → APPROVED (steward) → IN_PROGRESS; a source owner deciding the root cause
→ `403`; a decision with a stale `row_version` → `409 stale`. Admin: role grant DATA_STEWARD and admin grant (both in
`access_audit`), revoking the deployer → `409 bootstrap_admin`. Outbox: 13 Teams + 7 email alert messages (SIMULATED —
no webhook / SMTP configured) + 3 in-app run summaries; alerts only for new failures (run 2/3 added none for repeats).

**Playwright** (`tests/e2e/smoke.py`, Chrome, bearer only for the app host): all 14 pages render with 0 app console
errors; Results drill-down, ER explorer levels (domain / entity / column), triage drawer and "View as Viewer" (run
button disabled, badge "Viewer") exercised. Screenshots: `docs/screenshots/01…18-*.png`.

## 17. Data model and row counts (after the three runs)

Unity Catalog (`serverless_stable_bico5u_catalog`), 38 tables, every one 1–100 rows (+ 7 views):

| Schema | Table: rows |
|---|---|
| stryker_uc11_src_sap / _sfdc / _oracle / _jde | vbap 46 · account 37 · ra_customer_trx_all 37 · f4211 44 |
| stryker_uc11_landing | sap_vbap 49 · sfdc_account 72 · oracle_ra_customer_trx_all 52 · jde_f4211 44 · adls_inventory_snapshot 57 · adls_inventory_snapshot_rejects 3 · adls_price_list 24 · batch_control 11 |
| stryker_uc11_bronze | sap_vbap 49 · sfdc_account 72 · oracle_ra_customer_trx_all 52 · jde_f4211 44 · adls_inventory_snapshot 57 · adls_price_list 24 |
| stryker_uc11_silver | sales_order_item 44 · customer_account 34 · ar_invoice 39 · jde_sales_order_line 44 · inventory_position 52 · price_list 23 |
| stryker_uc11_data_recon | cfg_source_system 5 · cfg_dataset 6 · cfg_layer_object 24 · cfg_column_map 57 · cfg_rule 26 · cfg_expected_rule 9 · cfg_version 2 · recon_run 3 · recon_check_result 85 · recon_failure_detail 26 · recon_audit 21 · recon_alert 30 · recon_watermark 30 · demo_planted_defect 21 |

Volume `stryker_uc11_src_adls.landing_zone`: 2 inventory CSV files (30 rows each) + 1 price-list Parquet file (24 rows).

Lakebase `stryker_uc11_data_recon` (owner: app service principal), 20 tables, every one 1–100 rows: cfg_source_system 5 ·
cfg_dataset 6 · cfg_layer_object 24 · cfg_column_map 57 · cfg_rule 26 · cfg_expected_rule 9 · config_change 13 ·
config_publication 2 · onboarding_request 1 · run_request 4 · run_summary 3 · triage_item 24 · triage_event 51 ·
notification_outbox 23 · alert_route 7 · app_setting 4 · app_admin 1 · app_user_role 1 · access_audit 2 · schema_migrations 4.

## 18. How to redeploy

* Code only: `scripts/deploy.sh --code-only` (build → bundle deploy → app deploy).
* Full / new workspace: change the bundle variables (`catalog`, `warehouse_id`, `lakebase_project`) and the host in
  `databricks.yml`, then `scripts/deploy.sh`.
* Demo reset: Admin & Demo → "Reset to day 1", then run the reconciliation.

## 15. Found and fixed

| # | Found | Fix |
|---|---|---|
| 1 | Hash drill-down reported Oracle silver exact duplicates as "different row hash" (multiset per key differed only in count) | separate `duplicate_keys` metric (same hash set, different counts) with DUPLICATE_ON_RIGHT samples |
| 2 | Root cause listed expected rules that removed 0 rows | only rules with an effect are cited |
| 3 | ADLS uom case change was LOW severity for values but HIGH for the hash check (unit FAIL) | dataset override `R-ADLS-SS-HASH` (LOW, warn 0, fail 5), published in v2 |
| 4 | Lakebase migrations / seeding as the local user would make the user own the schema | app service principal runs migrations + seed at startup; local tooling only reads/cleans |
| 5 | Day-1 in-flight SAP change was missing from landing B1 in the generator (old version must be extracted) | B1 extraction captured before the late change |
| 6 | ANSI mode could abort a scan on `CAST('N/A' AS INT)` | `try_cast` / `try_to_timestamp` in every transform + ANSI off where settable |
| 7 | Result rows at check grain would exceed the 100-row cap after one run | nested unit grain + flattening views + retention |
| 8 | Triage live test hit 409 after a comment (row_version bump) | expected optimistic-concurrency behaviour; client refetches before the next action |
| 9 | ER module reference tests assumed bronze/silver/gold/ml lane order | gold/ml lanes kept after this app's lanes |
| 10 | How It Works horizontal labels overlapped between closely spaced boxes | wider grid, labels only on long / vertical edges |

## 16. Limitations and deviations

* Teams / email: no webhook or SMTP relay in this workspace → messages are **SIMULATED** (fully rendered in the
  Outbox); adapters post an Adaptive Card / send SMTP when `TEAMS_WEBHOOK_URL` / `SMTP_*` are configured.
* Sources are simulated UC schemas / a UC Volume (no real SAP/Salesforce/Oracle/JDE connectivity); AWS instead of Azure.
* Incremental windows do not re-compare older batches; the PAUSED schedule + `mode=full` runs cover that.
* Result detail keeps the latest 3 runs (100-row demo cap); `recon_run` keeps the full trend history.
* TypeScript 7.1.0-dev is used (no 7.0.x build on the npm proxy); Python tests run on 3.11 with FastAPI 0.165.
* No AI agent / LLM in this app (root causes are deterministic), so the agentic-layer rules do not apply.
