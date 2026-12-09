"""The ONE guarded read choke point: Lakebase → SQL warehouse → labelled synthetic fallback.

Every read endpoint calls ``read(...)`` with the tiers it has. A tier that raises (or whose circuit breaker is open)
is skipped and its reason recorded; the synthetic tier never fails. The response always carries ``source``,
``as_of`` and ``degraded_reason`` so the UI's source pill can say exactly where the page came from — reads never
answer 5xx. ``RECON_FORCE_TIER`` pins a tier (tests / demos of the degraded path).
"""
from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from typing import Any, Callable

from backend.core.breakers import BREAKERS
from backend.core.config import get_settings
from backend.core.jsonutil import clean, iso_ts

log = logging.getLogger("recon.tiers")
Fn = Callable[[], dict[str, Any]]


def _now() -> str:
    return iso_ts(dt.datetime.now(dt.timezone.utc))


def read(name: str, *, lakebase: Fn | None = None, warehouse: Fn | None = None, synthetic: Fn) -> dict[str, Any]:
    force = get_settings().force_tier
    reasons: list[str] = []
    for tier, fn in (("lakebase", lakebase), ("warehouse", warehouse)):
        if fn is None:
            continue
        if force and force != tier:
            reasons.append(f"{tier} skipped (RECON_FORCE_TIER={force})")
            continue
        breaker = BREAKERS.get(tier)
        if tier == "warehouse" and breaker and breaker.is_open():
            reasons.append(f"warehouse circuit open: {breaker.last_error}")
            continue
        try:
            payload = fn()
            if tier == "warehouse" and breaker:
                breaker.ok()
            return {**clean(payload), "source": tier, "as_of": _now(), "degraded_reason": "; ".join(reasons) or None}
        except Exception as exc:  # noqa: BLE001 — degrade to the next tier, never 5xx
            msg = getattr(exc, "detail", None) or f"{type(exc).__name__}: {str(exc)[:240]}"
            reasons.append(f"{tier}: {msg}")
            transient = getattr(exc, "transient", True)
            if tier == "warehouse" and breaker and transient:
                breaker.fail(msg)
            log.info("%s read via %s failed: %s", name, tier, msg)
    payload = synthetic()
    return {**clean(payload), "source": "synthetic", "as_of": _now(),
            "degraded_reason": "; ".join(reasons) or "no live tier configured"}


_cache: dict[str, tuple[float, Any]] = {}
_cache_lock = threading.Lock()


def cached(key: str, ttl_s: float, fn: Callable[[], Any]) -> Any:
    """TTL cache for warehouse reads (keeps dashboards fast and avoids 504s); failures are not cached."""
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl_s:
            return hit[1]
    value = fn()
    with _cache_lock:
        _cache[key] = (time.time(), value)
        if len(_cache) > 500:
            for k, _ in sorted(_cache.items(), key=lambda kv: kv[1][0])[:100]:
                _cache.pop(k, None)
    return value


def invalidate(prefix: str = "") -> None:
    with _cache_lock:
        for k in [k for k in _cache if k.startswith(prefix)]:
            _cache.pop(k, None)
