# Created workspace resources — stryker-uc11-data-recon

Workspace: https://fevm-serverless-stable-bico5u.cloud.databricks.com (id 7474646946702553). Everything below was
created by this build (bundle `stryker_uc11_data_recon`, target `dev`, plus the estate job and the app at runtime);
nothing else was modified.

| Type | Name / id | Link |
|---|---|---|
| Databricks App | `stryker-uc11-data-recon` (SP client id `9d617899-d08b-444e-9b8d-d91f3ace6c79`) | https://stryker-uc11-data-recon-7474646946702553.aws.databricksapps.com |
| Job | `stryker-uc11-data-recon-run` (id 994988370503444, schedule PAUSED) | https://fevm-serverless-stable-bico5u.cloud.databricks.com/jobs/994988370503444 |
| Job | `stryker-uc11-data-recon-estate` (id 113941765452047) | https://fevm-serverless-stable-bico5u.cloud.databricks.com/jobs/113941765452047 |
| AI/BI dashboard | `stryker-uc11-data-recon · Reconciliation dashboard` (id 01f1f3addbe1166a9b673de8c5b2f8ba) | https://fevm-serverless-stable-bico5u.cloud.databricks.com/dashboardsv3/01f1f3addbe1166a9b673de8c5b2f8ba/published |
| UC schema | `serverless_stable_bico5u_catalog.stryker_uc11_data_recon` (framework: cfg_*, recon_*, views, test oracle) | https://fevm-serverless-stable-bico5u.cloud.databricks.com/explore/data/serverless_stable_bico5u_catalog/stryker_uc11_data_recon |
| UC schema | `…stryker_uc11_src_sap`, `…stryker_uc11_src_sfdc`, `…stryker_uc11_src_oracle`, `…stryker_uc11_src_jde` (simulated sources) | /explore/data/serverless_stable_bico5u_catalog/stryker_uc11_src_sap (etc.) |
| UC schema + volume | `…stryker_uc11_src_adls` + volume `landing_zone` (CSV / Parquet drops) | /explore/data/volumes/serverless_stable_bico5u_catalog/stryker_uc11_src_adls/landing_zone |
| UC schema | `…stryker_uc11_landing`, `…stryker_uc11_bronze`, `…stryker_uc11_silver` | /explore/data/serverless_stable_bico5u_catalog/stryker_uc11_landing (etc.) |
| UC tables | 38 tables + 7 views across the schemas above (all 1–100 rows) | see docs/PROJECT_DOCUMENTATION.md §17 |
| UC grants | app SP: USE CATALOG; USE SCHEMA + SELECT on the 9 `stryker_uc11_*` schemas; MODIFY on the 7 `cfg_*` tables; READ VOLUME on `landing_zone` | `scripts/grants.py` |
| Lakebase schema | `stryker_uc11_data_recon` in `projects/stryker-demo` / `production` / `databricks_postgres` (owner: app SP), 20 tables | https://fevm-serverless-stable-bico5u.cloud.databricks.com/lakebase/projects/stryker-demo |
| Lakebase role | `dbrx-apps-9d617899-…` (LAKEBASE_OAUTH_V1, created by the app's postgres resource) | — |
| Bundle root | `/Workspace/Users/suryasai.turaga@databricks.com/.bundle/stryker_uc11_data_recon/dev` | — |

Removed during the build (created by this build only): the first smoke-test run's result rows / tables
(`recon_*`, recreated by the next run) and the matching Lakebase mirror rows, so the acceptance runs start clean.
