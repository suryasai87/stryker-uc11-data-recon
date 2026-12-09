#!/usr/bin/env bash
# Deploy stryker-uc11-data-recon end to end (idempotent).
#
#   scripts/deploy.sh                 full: build → bundle deploy → (first time: estate day1 + publish seed) → app → grants → verify
#   scripts/deploy.sh --code-only     build + bundle deploy + app deploy only
#
# Order matters: the bundle creates the jobs, dashboard and app; the app service principal exists only after the app is
# created, so the UC grants run after `bundle run`; the app SP creates and owns its Lakebase schema at first start.
set -euo pipefail
PROFILE="${PROFILE:-fevm-serverless-stable-bico5u}"
CODE_ONLY=false
[[ "${1:-}" == "--code-only" ]] && CODE_ONLY=true
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
DB="databricks --profile $PROFILE"
log() { printf '\n\033[1;36m▶ %s\033[0m\n' "$*"; }

log "1/6 build (vendor engine into app/recon, UI → app/static)"
scripts/build.sh
log "2/6 bundle validate + deploy"
$DB bundle validate >/dev/null
$DB bundle deploy
if [[ "$CODE_ONLY" == false ]]; then
  EST=$($DB bundle summary -o json | python3 -c "import json,sys; print(json.load(sys.stdin)['resources']['jobs']['estate']['id'])")
  log "3/6 simulated estate (day1) if missing"
  if ! .venv/bin/python scripts/sql.py "SELECT 1 FROM serverless_stable_bico5u_catalog.stryker_uc11_landing.batch_control LIMIT 1" >/dev/null 2>&1; then
    $DB jobs run-now --json "{\"job_id\": $EST, \"job_parameters\": {\"scenario\": \"day1\"}}"
  fi
  log "4/6 bootstrap config v1 into Delta if missing (the app adopts it at first start)"
  .venv/bin/python scripts/sql.py "SELECT 1 FROM serverless_stable_bico5u_catalog.stryker_uc11_data_recon.cfg_version LIMIT 1" >/dev/null 2>&1 \
    || .venv/bin/python scripts/sql.py --publish-seed
fi
log "5/6 app deploy + start"
$DB bundle run recon_app
SP=$($DB apps get stryker-uc11-data-recon -o json | python3 -c "import json,sys; print(json.load(sys.stdin)['service_principal_client_id'])")
if [[ "$CODE_ONLY" == false ]]; then
  log "6/6 UC grants for the app service principal $SP"
  .venv/bin/python scripts/grants.py "$SP"
fi
log "verify"
$DB apps get stryker-uc11-data-recon -o json | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['url'], d['app_status']['state'], d['compute_status']['state'], d['active_deployment']['status']['state'])"
