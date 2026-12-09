#!/usr/bin/env bash
# Build the deployable app folder: vendor the engine's pure modules into app/recon and build the UI into app/static.
#   scripts/build.sh            vendor + UI build
#   scripts/build.sh --no-ui    vendor only
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
rm -rf app/recon
mkdir -p app/recon
# The app imports only Spark-free modules; engine.py / store.py / tasks stay with the jobs.
for f in __init__ spec config window rootcause schema publish seed_config summary; do cp "recon/$f.py" "app/recon/$f.py"; done
echo "vendored recon/ → app/recon"
if [[ "${1:-}" != "--no-ui" ]]; then
  ( cd frontend && { [[ -d node_modules ]] || npm ci --no-audit --no-fund; } && npm run build )
  test -f app/static/index.html || { echo "UI build did not produce app/static/index.html" >&2; exit 1; }
fi
