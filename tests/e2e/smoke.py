"""Playwright smoke of every page on the deployed app (real Chrome, OAuth bearer injected only for the app host).

  uv run --with playwright --index-url https://pypi-proxy.dev.databricks.com/simple/ python tests/e2e/smoke.py
Screenshots → docs/screenshots/. Exits non-zero when a page fails to render or the app logs console errors.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

APP = os.environ.get("RECON_APP_URL", "https://stryker-uc11-data-recon-7474646946702553.aws.databricksapps.com")
OAUTH = os.environ.get("RECON_OAUTH_PROFILE", "fevm-serverless-stable-bico5u-oauth")
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "docs", "screenshots")
PAGES = [
    ("01-how-it-works", "/how-it-works", "flow-card"),
    ("02-dashboard", "/", "matrix"),
    ("03-results", "/results", "results-tree"),
    ("04-datasets", "/datasets", "datasets-table"),
    ("05-dataset-sap", "/datasets/SAP.VBAP", "lineage"),
    ("06-dataset-price-list", "/datasets/ADLS.PRICE_LIST", "lineage"),
    ("07-runs", "/runs", "runs-table"),
    ("08-triage", "/triage", "triage-table"),
    ("09-config", "/config", "config-table"),
    ("10-changes", "/changes", "publications"),
    ("11-onboarding", "/onboarding", "onb-table"),
    ("12-notifications", "/notifications", "outbox-table"),
    ("13-data-model", "/data-model", "erd"),
    ("14-admin", "/admin", "roles-card"),
]


def main() -> int:
    token = json.loads(subprocess.run(["databricks", "auth", "token", "--profile", OAUTH, "-o", "json"], capture_output=True,
                                      text=True, check=True).stdout)["access_token"]
    host = urlparse(APP).netloc
    os.makedirs(OUT, exist_ok=True)
    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000})

        def add_auth(route):
            if urlparse(route.request.url).netloc == host:
                route.continue_(headers={**route.request.headers, "authorization": f"Bearer {token}"})
            else:
                route.continue_()
        ctx.route("**/*", add_auth)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        for name, path, testid in PAGES:
            errors.clear()
            page.goto(APP + path, wait_until="networkidle", timeout=120000)
            try:
                page.get_by_test_id(testid).first.wait_for(state="visible", timeout=90000)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{path}: [data-testid={testid}] not visible ({type(exc).__name__})")
            page.wait_for_timeout(1200)
            boundary = page.locator("text=could not load").count()
            pills = page.get_by_test_id("source-pill")
            pill = pills.nth(pills.count() - 1).get_attribute("data-source") if pills.count() else None
            page.screenshot(path=os.path.join(OUT, f"{name}.png"), full_page=False)
            app_errors = [e for e in errors if "favicon" not in e and "fonts.g" not in e]
            status = "OK" if not app_errors and not boundary else "FAIL"
            if status == "FAIL":
                failures.append(f"{path}: {app_errors[:3]} boundary={boundary}")
            print(f"{status:4} {path:<28} source={pill} console_errors={len(app_errors)}")
        # interactions: results drill-down, ER levels, triage drawer, view-as persona
        page.goto(APP + "/results?status=FAIL", wait_until="networkidle")
        page.get_by_test_id("check-row").first.locator("button").first.click()
        page.get_by_test_id("check-detail").first.wait_for(timeout=30000)
        page.screenshot(path=os.path.join(OUT, "15-results-drilldown.png"))
        page.goto(APP + "/data-model", wait_until="networkidle")
        for lvl in ("domain", "entity", "column"):
            page.get_by_test_id(f"erd-level-{lvl}").click()
            page.wait_for_timeout(1500)
            page.screenshot(path=os.path.join(OUT, f"16-data-model-{lvl}.png"))
        page.goto(APP + "/triage?x=1", wait_until="networkidle")
        page.get_by_test_id("triage-filter-ALL").click()
        page.get_by_test_id("triage-table").locator("tbody tr").first.click()
        page.get_by_test_id("engine-root-cause").wait_for(timeout=30000)
        page.screenshot(path=os.path.join(OUT, "17-triage-drawer.png"))
        page.goto(APP + "/", wait_until="networkidle")
        page.get_by_test_id("view-as").select_option("VIEWER")
        page.wait_for_timeout(2500)
        disabled = page.get_by_test_id("run-button").is_disabled()
        badge = page.get_by_test_id("role-badge").inner_text()
        print(f"view-as VIEWER: run button disabled={disabled}, role badge={badge!r}")
        if not disabled:
            failures.append("view-as VIEWER did not disable the run button")
        page.screenshot(path=os.path.join(OUT, "18-view-as-viewer.png"))
        page.get_by_test_id("view-as").select_option("")
        page.wait_for_timeout(1000)
        browser.close()
    if failures:
        print("FAILURES:\n  " + "\n  ".join(failures))
        return 1
    print(f"all {len(PAGES)} pages rendered without app console errors; screenshots in {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
