"""Run-level summary and the alert rule (pure Python, unit-tested offline; used by the summarize task)."""
from __future__ import annotations

import datetime as dt
from typing import Any

from recon import spec


def summarize_units(units: list[dict]) -> dict[str, Any]:
    checks = [c for u in units for c in (u.get("checks") or [])]
    st = [c["status"] for c in checks]
    return {
        "datasets": len({u["dataset_id"] for u in units}), "units": len(units), "checks": len(checks),
        "n_pass": st.count("PASS"), "n_warning": st.count("WARNING"), "n_fail": st.count("FAIL"),
        "n_error": st.count("ERROR"), "n_skipped": st.count("SKIPPED"),
        "n_expected": sum(1 for c in checks if c.get("classification") == "EXPECTED_DIFFERENCE"),
        "result": {"ERROR": "FAIL", "SKIPPED": "PASS"}.get(spec.worst(st), spec.worst(st)) if st else "PASS",
    }


_SEV_RANK = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}


def alerts_for(run_id: str, units: list[dict], criticality: dict[str, str], when: dt.datetime) -> list[dict]:
    """Alert rule: a unit with a FAILed check of severity CRITICAL/HIGH, or any FAIL/ERROR on a CRITICAL/HIGH
    dataset, raises one alert (severity = the higher of check severity and dataset criticality)."""
    out = []
    for u in units:
        bad = [c for c in (u.get("checks") or []) if c["status"] in ("FAIL", "ERROR")]
        if not bad:
            continue
        crit = criticality.get(u["dataset_id"], "MEDIUM")
        check_sev = max((c.get("severity") or "LOW" for c in bad), key=lambda s: _SEV_RANK.get(s, 0))
        if _SEV_RANK.get(check_sev, 0) < 3 and _SEV_RANK.get(crit, 0) < 3:
            continue
        sev = check_sev if _SEV_RANK.get(check_sev, 0) >= _SEV_RANK.get(crit, 0) else crit
        worst_c = sorted(bad, key=lambda c: (c["status"] != "ERROR", -_SEV_RANK.get(c.get("severity") or "LOW", 0)))[0]
        pair_label = spec.PAIRS[u["layer_pair"]].label
        out.append({"alert_id": f"{run_id}|{u['dataset_id']}|{u['layer_pair']}", "run_id": run_id,
                    "dataset_id": u["dataset_id"], "layer_pair": u["layer_pair"], "severity": sev,
                    "title": f"{u['dataset_id']} · {pair_label}: {len(bad)} check(s) "
                             f"{'errored' if worst_c['status'] == 'ERROR' else 'failed'} "
                             f"({', '.join(sorted({c['check_type'] for c in bad}))})",
                    "message": worst_c.get("root_cause") or "", "created_at": when})
    return out
