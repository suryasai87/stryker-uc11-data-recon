"""Roles, permissions, admins and the admin-only "View as role" switch.

Roles (highest first): RECON_ADMIN › DATA_STEWARD › DATA_ENGINEER › SOURCE_OWNER › VIEWER. Every signed-in user
is at least a VIEWER. App admins = bootstrap admins from the deployment (RECON_PLATFORM_ADMINS, the deployer first)
∪ active grants in ``app_admin``; an admin is effectively RECON_ADMIN. Admins may send ``X-View-As-Role`` to walk
another persona: permissions are then computed for that role (an admin can always switch back).
Grants are cached for 10 s and invalidated on every grant/revoke; every grant/revoke is audited and the last admin
cannot be removed.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

from fastapi import Request

from backend.core import lakebase
from backend.core.config import get_settings
from backend.core.errors import Conflict, Forbidden, ValidationFailed
from backend.core.identity import Actor, actor_from_headers, is_email, normalise_email
from backend.domain.pgschema import ROLES

log = logging.getLogger("recon.roles")
RANK = {r: i for i, r in enumerate(reversed(ROLES))}     # VIEWER 0 … RECON_ADMIN 4
ROLE_LABEL = {"RECON_ADMIN": "Recon admin", "DATA_STEWARD": "Data steward", "DATA_ENGINEER": "Data engineer",
              "SOURCE_OWNER": "Source owner", "VIEWER": "Viewer"}
ROLE_HELP = {
    "RECON_ADMIN": "Manages roles, demo loads and settings; can do everything.",
    "DATA_STEWARD": "Approves configuration changes and onboarding, publishes config, decides root causes.",
    "DATA_ENGINEER": "Authors config drafts and onboarding requests, triggers runs, works triage items.",
    "SOURCE_OWNER": "Acknowledges and comments on failures of the source systems they own.",
    "VIEWER": "Reads dashboards, results and history.",
}
PERMISSIONS: dict[str, str] = {
    "triage.comment": "SOURCE_OWNER", "triage.ack": "SOURCE_OWNER", "triage.manage": "DATA_ENGINEER",
    "triage.decide": "DATA_STEWARD", "config.draft": "DATA_ENGINEER", "config.approve": "DATA_STEWARD",
    "config.publish": "DATA_STEWARD", "onboarding.request": "DATA_ENGINEER", "onboarding.approve": "DATA_STEWARD",
    "run.trigger": "DATA_ENGINEER", "notifications.retry": "DATA_STEWARD", "estate.simulate": "RECON_ADMIN",
    "admin.roles": "RECON_ADMIN", "settings.edit": "RECON_ADMIN",
}
TTL_S = 10.0
_lock = threading.Lock()
_cache: dict = {"at": 0.0, "admins": {}, "roles": {}, "ok": False}


@dataclass
class Principal:
    email: str
    display_name: str | None
    is_admin: bool
    admin_source: str | None
    roles: list[str]
    effective_role: str
    viewing_as: str | None
    permissions: list[str] = field(default_factory=list)

    def can(self, perm: str) -> bool:
        return perm in self.permissions

    def as_dict(self) -> dict:
        return {"email": self.email, "display_name": self.display_name, "is_admin": self.is_admin,
                "admin_source": self.admin_source, "roles": self.roles, "effective_role": self.effective_role,
                "effective_role_label": ROLE_LABEL[self.effective_role], "viewing_as": self.viewing_as,
                "permissions": self.permissions, "all_roles": [{"role": r, "label": ROLE_LABEL[r], "help": ROLE_HELP[r]}
                                                               for r in ROLES]}


def _load() -> tuple[dict, dict]:
    with lakebase.connection(timeout=5.0) as conn:
        admins = {str(r["email"]).lower(): r for r in lakebase.fetch_all(
            conn, "SELECT email, granted_by, granted_at, reason FROM app_admin WHERE revoked_at IS NULL")}
        roles: dict[str, list[str]] = {}
        for r in lakebase.fetch_all(conn, "SELECT email, role FROM app_user_role WHERE revoked_at IS NULL"):
            roles.setdefault(str(r["email"]).lower(), []).append(r["role"])
    return admins, roles


def grants() -> tuple[dict, dict]:
    if not lakebase.configured():
        return {}, {}
    with _lock:
        if time.time() - _cache["at"] < TTL_S:
            return dict(_cache["admins"]), dict(_cache["roles"])
    try:
        admins, roles = _load()
        ok = True
    except Exception as exc:  # noqa: BLE001 — store down: bootstrap admins still work
        admins, roles, ok = {}, {}, False
        log.info("role store unavailable: %s", getattr(exc, "detail", exc))
    with _lock:
        _cache.update(at=time.time(), admins=admins, roles=roles, ok=ok)
    return dict(admins), dict(roles)


def invalidate() -> None:
    with _lock:
        _cache["at"] = 0.0


def admin_source(email: str) -> str | None:
    e = normalise_email(email)
    s = get_settings()
    if e and e == s.deployer:
        return "deployer"
    if e in s.platform_admins:
        return "bootstrap"
    if e in grants()[0]:
        return "granted"
    return None


def principal(actor: Actor, view_as: str | None = None) -> Principal:
    src = admin_source(actor.email) if not actor.anonymous else None
    is_admin = src is not None
    roles = sorted(set(grants()[1].get(actor.email, [])) | ({"RECON_ADMIN"} if is_admin else set()),
                   key=lambda r: -RANK[r])
    actual = roles[0] if roles else "VIEWER"
    viewing = None
    if view_as and is_admin and view_as in RANK and view_as != "RECON_ADMIN":
        viewing = view_as
    effective = viewing or actual
    perms = sorted(p for p, need in PERMISSIONS.items() if RANK[effective] >= RANK[need])
    if actor.anonymous:
        perms = []
    return Principal(actor.email, actor.display_name, is_admin, src, roles or ["VIEWER"], effective, viewing, perms)


def current(request: Request) -> Principal:
    """FastAPI dependency."""
    actor = actor_from_headers(request)
    return principal(actor, (request.headers.get("x-view-as-role") or "").strip().upper() or None)


def require(p: Principal, perm: str) -> None:
    if not p.can(perm):
        need = ROLE_LABEL[PERMISSIONS[perm]]
        as_ = f" (viewing as {ROLE_LABEL[p.viewing_as]})" if p.viewing_as else ""
        raise Forbidden(f"this action needs the {need} role or higher — you are {ROLE_LABEL[p.effective_role]}{as_}",
                        code="forbidden")


# --------------------------------------------------------------------------------------------------------------------
# Admin operations (audited, last-admin guard)
# --------------------------------------------------------------------------------------------------------------------


def list_access() -> dict:
    s = get_settings()
    with lakebase.connection() as conn:
        admins = lakebase.fetch_all(conn, "SELECT email, granted_by, granted_at, reason FROM app_admin "
                                          "WHERE revoked_at IS NULL ORDER BY email")
        roles = lakebase.fetch_all(conn, "SELECT id, email, role, granted_by, granted_at, reason FROM app_user_role "
                                         "WHERE revoked_at IS NULL ORDER BY email, role")
        audit = lakebase.fetch_all(conn, "SELECT id, at, actor, action, target_email, role, reason FROM access_audit "
                                         "ORDER BY at DESC, id DESC LIMIT 50")
    return {"bootstrap_admins": [{"email": e, "source": "deployer" if e == s.deployer else "bootstrap"}
                                 for e in s.platform_admins],
            "admins": admins, "roles": roles, "audit": audit,
            "role_catalog": [{"role": r, "label": ROLE_LABEL[r], "help": ROLE_HELP[r]} for r in ROLES]}


def _validate_target(email: str, reason: str) -> str:
    e = normalise_email(email)
    if not is_email(e):
        raise ValidationFailed("a valid email address is required")
    if len((reason or "").strip()) < 5:
        raise ValidationFailed("a reason of at least 5 characters is required")
    return e


def grant_role(p: Principal, email: str, role: str, reason: str) -> dict:
    require(p, "admin.roles")
    e = _validate_target(email, reason)
    role = (role or "").upper()
    if role not in RANK:
        raise ValidationFailed(f"role must be one of {', '.join(ROLES)}")
    with lakebase.connection() as conn, conn.transaction():
        if role == "RECON_ADMIN":
            row = conn.execute("SELECT 1 FROM app_admin WHERE email = %s AND revoked_at IS NULL", (e,)).fetchone()
            if row:
                raise Conflict(f"{e} is already an app admin", code="duplicate")
            conn.execute("INSERT INTO app_admin (email, granted_by, reason) VALUES (%s, %s, %s) ON CONFLICT (email) DO "
                         "UPDATE SET granted_by = EXCLUDED.granted_by, granted_at = now(), reason = EXCLUDED.reason, "
                         "revoked_at = NULL, revoked_by = NULL", (e, p.email, reason.strip()))
            action = "GRANT_ADMIN"
        else:
            row = conn.execute("SELECT 1 FROM app_user_role WHERE email = %s AND role = %s AND revoked_at IS NULL",
                               (e, role)).fetchone()
            if row:
                raise Conflict(f"{e} already has {role}", code="duplicate")
            conn.execute("INSERT INTO app_user_role (email, role, granted_by, reason) VALUES (%s, %s, %s, %s)",
                         (e, role, p.email, reason.strip()))
            action = "GRANT_ROLE"
        conn.execute("INSERT INTO access_audit (actor, action, target_email, role, reason) VALUES (%s, %s, %s, %s, %s)",
                     (p.email, action, e, role, reason.strip()))
    invalidate()
    return {"ok": True, "email": e, "role": role, "action": action}


def revoke_role(p: Principal, email: str, role: str, reason: str) -> dict:
    require(p, "admin.roles")
    e = _validate_target(email, reason)
    role = (role or "").upper()
    s = get_settings()
    with lakebase.connection() as conn, conn.transaction():
        if role == "RECON_ADMIN":
            if e in s.platform_admins:
                raise Conflict(f"{e} is a bootstrap admin from the deployment and cannot be revoked in the app",
                               code="bootstrap_admin")
            row = conn.execute("SELECT 1 FROM app_admin WHERE email = %s AND revoked_at IS NULL FOR UPDATE", (e,)).fetchone()
            if not row:
                raise Conflict(f"{e} is not an app admin", code="not_admin")
            others = conn.execute("SELECT count(*) FROM app_admin WHERE revoked_at IS NULL AND email <> %s", (e,)).fetchone()[0]
            if others + len(s.platform_admins) == 0:
                raise Conflict("cannot revoke the last app admin", code="last_admin")
            conn.execute("UPDATE app_admin SET revoked_at = now(), revoked_by = %s WHERE email = %s", (p.email, e))
            action = "REVOKE_ADMIN"
        else:
            cur = conn.execute("UPDATE app_user_role SET revoked_at = now(), revoked_by = %s WHERE email = %s AND role = %s "
                               "AND revoked_at IS NULL", (p.email, e, role))
            if cur.rowcount == 0:
                raise Conflict(f"{e} does not have {role}", code="not_granted")
            action = "REVOKE_ROLE"
        conn.execute("INSERT INTO access_audit (actor, action, target_email, role, reason) VALUES (%s, %s, %s, %s, %s)",
                     (p.email, action, e, role, reason.strip()))
    invalidate()
    return {"ok": True, "email": e, "role": role, "action": action}
