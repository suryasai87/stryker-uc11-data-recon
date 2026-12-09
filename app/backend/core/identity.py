"""Who is calling.

On Databricks Apps the proxy authenticates the user and injects ``X-Forwarded-Email`` (and
``X-Forwarded-Preferred-Username``). Locally there is no proxy: ``RECON_LOCAL_USER`` (set by
``scripts/run_local.sh`` from ``databricks current-user me``) is used. On Apps a request without the
header is treated as anonymous — never as the app service principal.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from fastapi import Request

from backend.core.config import get_settings

EMAIL_RE = re.compile(r"^[^@\s\"'<>\\,;]+@[^@\s\"'<>\\,;]+\.[^@\s\"'<>\\,;]+$")
ANONYMOUS = "anonymous@unknown"


@dataclass(frozen=True)
class Actor:
    email: str
    display_name: str | None = None

    @property
    def anonymous(self) -> bool:
        return self.email == ANONYMOUS


def normalise_email(value: str | None) -> str:
    return (value or "").strip().strip('"').lower()


def is_email(value: str | None) -> bool:
    return bool(value) and bool(EMAIL_RE.match(value or ""))


def actor_from_headers(headers: "dict[str, str] | Request") -> Actor:
    get = headers.headers.get if isinstance(headers, Request) else headers.get
    email = normalise_email(get("x-forwarded-email"))
    preferred = (get("x-forwarded-preferred-username") or "").strip()
    if not email and is_email(normalise_email(preferred)):
        email = normalise_email(preferred)
    if not email:
        settings = get_settings()
        email = settings.local_user if (settings.local_user and not settings.on_databricks_apps) else ANONYMOUS
    display = preferred if preferred and normalise_email(preferred) != email else None
    return Actor(email=email, display_name=display)


def current_actor(request: Request) -> Actor:
    """FastAPI dependency: ``actor: Actor = Depends(current_actor)``."""
    return actor_from_headers(request)
