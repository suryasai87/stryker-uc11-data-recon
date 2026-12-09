# Stryker UC11 — Generic End-to-End Data Reconciliation Framework

A **metadata-driven, reusable PySpark reconciliation framework** that validates data as it travels
**Source → Landing/Raw → Bronze → Silver** for SAP, Salesforce, Oracle EBS, JD Edwards and ADLS file drops — with
**no source-specific code** — plus a Databricks App to author and approve the metadata, run and monitor reconciliations,
drill from source to record, and triage failures; and an AI/BI (Databricks SQL) dashboard over the same results.

| | |
|---|---|
| App | https://stryker-uc11-data-recon-7474646946702553.aws.databricksapps.com |
| Workflow | `stryker-uc11-data-recon-run` — https://fevm-serverless-stable-bico5u.cloud.databricks.com/jobs/994988370503444 |
| Estate builder | `stryker-uc11-data-recon-estate` — https://fevm-serverless-stable-bico5u.cloud.databricks.com/jobs/113941765452047 |
| AI/BI dashboard | https://fevm-serverless-stable-bico5u.cloud.databricks.com/dashboardsv3/01f1f3addbe1166a9b673de8c5b2f8ba/published |
| Unity Catalog | `serverless_stable_bico5u_catalog.stryker_uc11_*` (framework schema `stryker_uc11_data_recon`) |
| Lakebase | project `stryker-demo`, branch `production`, schema `stryker_uc11_data_recon` (owned by the app service principal) |
| Full documentation | [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md) |

## What is in the repo

```
recon/                 the reconciliation engine (PySpark) — generic, config-driven
  spec.py              vocabulary: layers, pairs, check types, statuses, transforms, type compatibility (pure)
  config.py            the 6 metadata entities, validation, rule resolution (pure)
  window.py            FULL / SNAPSHOT / INCREMENTAL / EMPTY windows by batch id or watermark (pure)
  rootcause.py         explainable root-cause sentences incl. value-pattern analysis (pure)
  schema.py publish.py summary.py seed_config.py   result DDL + views, config publisher, alert rule, sample metadata (pure)
  engine.py            Spark: layer loading, canonical projection, expected rules, the 10 checks, retries
  store.py             Spark: Delta DDL, config loading, writers, watermarks, retention
  tasks/               Workflows entry points: prepare, run_pair (×5), summarize
estate/                deterministic simulated estate with planted, labelled discrepancies (+ the Spark writer job)
app/                   Databricks App: FastAPI backend (app.py, backend/) + built UI (static/) + vendored pure engine
frontend/              React 19 + Vite 8 + Tailwind v4 + framer-motion + recharts (+ @xyflow ER explorer)
dashboards/            AI/BI dashboard generator + recon.lvdash.json
resources/             bundle resources: jobs, app, dashboard
scripts/               build, deploy, grants, SQL / Lakebase helpers, live acceptance driver
tests/                 pytest (engine logic, estate, API contract, domain), Playwright e2e smoke
docs/                  PROJECT_DOCUMENTATION.md + screenshots
```

## Quick start

```bash
uv venv --python 3.11 .venv && uv pip install --python .venv/bin/python --index-url https://pypi-proxy.dev.databricks.com/simple/ \
  fastapi==0.165.1 "uvicorn[standard]==0.55.0" databricks-sdk==0.173.0 "psycopg[binary]==3.2.13" psycopg-pool==3.2.8 pytest httpx
.venv/bin/python -m pytest tests -q                # offline tests
(cd frontend && npm ci && npx vitest run)          # UI tests
scripts/deploy.sh                                  # bundle + app + grants (profile fevm-serverless-stable-bico5u)
.venv/bin/python scripts/live_demo.py run auto     # trigger a reconciliation through the app
```

Onboarding a new table is configuration only: **Onboard a Table** in the app (or `scripts/live_demo.py onboard`)
discovers the four layer objects, proposes the mapping, and on approval generates and publishes the config rows.
